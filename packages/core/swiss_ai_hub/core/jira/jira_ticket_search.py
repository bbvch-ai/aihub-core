import re
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Annotated, Any

from swiss_ai_hub.core.infrastructure.jira.jira_settings import JiraSettings
from swiss_ai_hub.core.jira.jira_authentication_error import JiraAuthenticationError
from swiss_ai_hub.core.jira.jira_client import JiraClient
from swiss_ai_hub.core.jira.jira_configuration_error import JiraConfigurationError
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig, JiraDeployment
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_project import JiraProject
from swiss_ai_hub.core.jira.jira_project_not_found_error import JiraProjectNotFoundError
from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_version import JiraVersion
from swiss_ai_hub.core.network.public_host_guard import PublicHostGuard

_PROJECT_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
_REFUSED_SIGN_IN = (401, 403)
_NOT_VISIBLE = (403, 404)


class JiraTicketSearch:
    """Every ticket of some projects that matches some JQL, read for an agent from its own connection config.

    It reads no agent configuration itself. Each mistake it checks for first would otherwise look like a release with
    no tickets: Jira answers a project the account cannot see, and on Cloud an invalid query, with zero results.
    """

    @classmethod
    async def find_tickets(
        cls,
        connection: Annotated[JiraConnectionConfig, "Where Jira is and how to sign in"],
        project_keys: Annotated[list[str], "Keys of the projects to read from; case and order do not matter"],
        clauses: Annotated[
            Sequence[str], "JQL every ticket must also match, e.g. an admin's filter and a version"
        ] = (),
    ) -> list[JiraTicket]:
        """Ordered by project and number. Checks, in this order: the configuration, the query's form, the host, the
        credentials, each project, each clause alone, the query itself; so a mistake is reported as what it is, not
        as the next check failing."""
        projects = cls._configured_projects(connection, project_keys)
        JiraJql.compose(projects, clauses)
        async with cls.session(connection, projects) as session:
            return await session.tickets(clauses)

    @classmethod
    async def find_versions(
        cls,
        connection: Annotated[JiraConnectionConfig, "Where Jira is and how to sign in"],
        project_keys: Annotated[list[str], "Keys of the projects whose versions to list; case and order do not matter"],
    ) -> list[JiraVersion]:
        """Every version of the given projects, archived ones included, project by project in Jira's own order.

        The same checks as a ticket search run first, so a version list that comes back empty means the projects have
        no versions, not that the account cannot see them.
        """
        async with cls.session(connection, project_keys) as session:
            return await session.versions()

    @classmethod
    @asynccontextmanager
    async def session(
        cls,
        connection: Annotated[JiraConnectionConfig, "Where Jira is and how to sign in"],
        project_keys: Annotated[list[str], "Keys of the projects to read from; case and order do not matter"],
    ) -> AsyncIterator[JiraSearchSession]:
        """One signed-in Jira for several reads, e.g. the versions, then a query validated and corrected in a loop.
        The configuration, host, credentials and each project are checked once, on entry."""
        projects = cls._configured_projects(connection, project_keys)
        async with cls._checked_client(connection, projects) as (client, details, account):
            account_id = cls._account_id(account, connection.deployment)
            yield JiraSearchSession(client, connection, details, account.get("timeZone"), account_id)

    @staticmethod
    def _account_id(account: dict[str, Any], deployment: JiraDeployment) -> str | None:
        """On Data Center the key, since an administrator can rename the username."""
        return account.get("accountId") if deployment == "cloud" else account.get("key") or account.get("name")

    @classmethod
    def _configured_projects(cls, connection: JiraConnectionConfig, project_keys: list[str]) -> list[str]:
        """The keys normalised, so a lowercase key is not taken for a renamed project; everything missing is named at
        once, before any request."""
        projects = sorted({key.strip().upper() for key in project_keys if key.strip()})
        problems = connection.problems() + cls._key_problems(projects)
        if problems:
            raise JiraConfigurationError(problems)
        return projects

    @classmethod
    @asynccontextmanager
    async def _checked_client(
        cls, connection: JiraConnectionConfig, projects: list[str]
    ) -> AsyncIterator[tuple[JiraClient, list[JiraProject], dict[str, Any]]]:
        """A client whose host, credentials and projects have been checked, with what Jira said of each project and
        of the account."""
        await cls._require_public_host(connection.base_url)
        async with JiraClient.connect(connection) as client:
            account = await cls._signed_in_account(client, connection.base_url)
            name = account.get("displayName") or "this account"
            yield client, [await cls._require_visible(client, project, name) for project in projects], account

    @staticmethod
    def _key_problems(projects: list[str]) -> list[str]:
        if not projects:
            return ["no project key is given"]
        invalid = [key for key in projects if not _PROJECT_KEY.match(key)]
        if invalid:
            return [f"{', '.join(invalid)} {'is' if len(invalid) == 1 else 'are'} not a Jira project key"]
        return []

    @staticmethod
    async def _require_public_host(base_url: str) -> None:
        """An agent administrator sets the URL, and agents reach the platform's own services."""
        try:
            await PublicHostGuard.require_public_async(
                base_url, JiraSettings().private_host_allow_list(), JiraSettings.ALLOW_LIST_VARIABLE
            )
        except ValueError as refused:
            raise JiraConfigurationError([str(refused)]) from refused

    @staticmethod
    async def _signed_in_account(client: JiraClient, base_url: str) -> dict[str, Any]:
        """A 404 or a redirect here means the URL leads to a web server but not to Jira's REST API, e.g. a missing
        or wrong context path; Data Center redirects such a path to its own error page."""
        try:
            return await client.myself()
        except JiraRequestError as refused:
            if refused.status_code in _REFUSED_SIGN_IN:
                raise JiraAuthenticationError(base_url, refused.status_code) from refused
            if refused.status_code == 404:
                raise JiraConfigurationError(
                    [
                        f"{base_url} has no Jira REST API (404 on {refused.path}); check the URL, including a Data "
                        "Center context path such as /jira"
                    ]
                ) from refused
            if 300 <= refused.status_code < 400:
                raise JiraConfigurationError([str(refused)]) from refused
            raise

    @staticmethod
    async def _require_visible(client: JiraClient, project: str, account: str) -> JiraProject:
        """Jira keeps answering a renamed project's old key, but its tickets carry the new one."""
        try:
            answer = await client.project(project)
        except JiraRequestError as refused:
            if refused.status_code not in _NOT_VISIBLE:
                raise
            raise JiraProjectNotFoundError(project, account) from refused
        if answer.get("key", project) != project:
            raise JiraProjectNotFoundError(project, account, renamed_to=answer["key"])
        return JiraProject.from_answer(answer, project)
