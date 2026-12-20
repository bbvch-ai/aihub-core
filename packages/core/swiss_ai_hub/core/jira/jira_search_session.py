from collections.abc import Sequence
from typing import Annotated, Any

from swiss_ai_hub.core.jira.jira_client import JiraClient
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_project import JiraProject
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_version import JiraVersion


class JiraSearchSession:
    """One signed-in Jira whose host, credentials and projects have been checked, for several reads in a row.

    Opened with `JiraTicketSearch.session`. Each clause is validated by Jira on its own before the clauses are
    validated combined: parenthesised, a clause such as ``issuetype = Bug) OR (labels = internal`` would otherwise
    close its own parentheses and escape the project restriction and every other clause, and the combination alone
    would still be valid. A clause Jira accepted is remembered, so a caller correcting another clause in a loop asks
    Jira only about what changed. `projects` holds the keys; `project_details` what Jira said of each project when the
    session was opened, its name and issue types, at no extra request.
    """

    def __init__(
        self,
        client: Annotated[JiraClient, "A client whose host, credentials and projects have been checked"],
        connection: Annotated[JiraConnectionConfig, "The connection the client was opened with; its ticket cap"],
        projects: Annotated[list[JiraProject], "The projects every ticket must belong to, as Jira described them"],
    ):
        self._client = client
        self._connection = connection
        self.projects = [project.key for project in projects]
        self.project_details = list(projects)
        self._problems_of: dict[str, list[str]] = {}

    async def versions(self) -> list[JiraVersion]:
        """Every version of the projects, archived ones included, project by project in Jira's own order."""
        return [
            JiraVersion.from_answer(answer, project)
            for project in self.projects
            for answer in await self._client.project_versions(project)
        ]

    async def missing_tickets(self, keys: Annotated[Sequence[str], "Ticket keys, e.g. ALPHA-12"]) -> list[str]:
        """The keys, in their order, that name no ticket the account may read, one request each. Jira's validation
        would say so too, but only in words of the account's language."""
        return [key for key in dict.fromkeys(keys) if not await self._client.issue_exists(key)]

    async def check(
        self, clauses: Annotated[Sequence[str], "JQL conditions every ticket must match; empty ones are skipped"]
    ) -> str:
        """The query the clauses make, once each has been validated alone and then all of them together.

        Each clause is stripped once, and that text is what is checked locally, sent to Jira, remembered and
        composed. Raises `JiraInvalidQueryError` naming the first failing clause by its index in ``clauses``, or no
        index when only the combination fails. Nothing is searched.
        """
        stripped = [clause.strip() for clause in clauses]
        composed = JiraJql.compose(self.projects, stripped)
        unchecked = [clause for clause in dict.fromkeys(stripped) if clause and clause not in self._problems_of]
        if unchecked:
            answers = await self._client.jql_problems(unchecked)
            self._problems_of.update(zip(unchecked, answers, strict=True))
        for index, clause in enumerate(stripped):
            if clause and self._problems_of[clause]:
                raise JiraInvalidQueryError(self._problems_of[clause], clause_index=index)
        [combined] = await self._client.jql_problems([composed])
        if combined:
            raise JiraInvalidQueryError(combined)
        return composed

    async def tickets(
        self, clauses: Annotated[Sequence[str], "JQL conditions every ticket must match; empty ones are skipped"]
    ) -> list[JiraTicket]:
        """Every matching ticket, ordered by project and number, after `check`; more than the connection's
        ``max_tickets`` fails instead of being cut short."""
        jql = await self.check(clauses)
        tickets = [
            self._own_ticket(hit)
            async for page in self._client.search(
                jql, JiraTicket.FIELDS, rendered=True, limit=self._connection.max_tickets
            )
            for hit in page
        ]
        return sorted(tickets, key=lambda ticket: (ticket.project, ticket.number))

    def _own_ticket(self, hit: dict[str, Any]) -> JiraTicket:
        """Each clause was validated alone, but a ticket of a project nobody configured must still never reach an
        agent's answer: Jira answered something other than what it was asked."""
        ticket = JiraTicket.from_search_hit(hit)
        if ticket.project not in self.projects:
            raise JiraMalformedAnswerError(
                f"Jira returned {ticket.key}, which is outside the configured projects; the search was scoped to "
                f"{', '.join(self.projects)}."
            )
        return ticket
