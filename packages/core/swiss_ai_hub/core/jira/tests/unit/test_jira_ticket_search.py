import asyncio

import pytest

from swiss_ai_hub.core.jira.jira_authentication_error import JiraAuthenticationError
from swiss_ai_hub.core.jira.jira_configuration_error import JiraConfigurationError
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_error import JiraError
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_project import JiraProject
from swiss_ai_hub.core.jira.jira_project_not_found_error import JiraProjectNotFoundError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch
from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira

_EDITIONS = ["cloud", "data_center"]


@pytest.fixture(autouse=True)
def _no_internal_host_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set explicitly, so a developer's own environment cannot make a test pass or fail."""
    monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", "")


def _jira(monkeypatch: pytest.MonkeyPatch, deployment: str, keys: tuple[str, ...] = ("AAA-1", "AAA-2")) -> FakeJira:
    jira = FakeJira(deployment=deployment, page_size=2)
    for key in keys:
        jira.add_issue(key)
    jira.install(monkeypatch)
    return jira


def _connection(deployment: str = "cloud", **overrides: object) -> JiraConnectionConfig:
    values = {"base_url": "https://acme.atlassian.net", "deployment": deployment, "email": "bot@acme.test"}
    return JiraConnectionConfig(**{**values, "api_token": "s3cret-token", **overrides})


class TestTickets:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_every_ticket_of_every_project_is_returned_across_pages(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        _jira(monkeypatch, deployment, ("AAA-1", "BBB-1", "AAA-2", "BBB-2", "AAA-3"))

        tickets = await JiraTicketSearch.find_tickets(_connection(deployment), ["AAA", "BBB"])

        assert [ticket.key for ticket in tickets] == ["AAA-1", "AAA-2", "AAA-3", "BBB-1", "BBB-2"]

    @pytest.mark.asyncio
    async def test_a_ticket_carries_its_description_as_markdown(self, monkeypatch: pytest.MonkeyPatch):
        _jira(monkeypatch, "data_center", ("AAA-1",))

        [ticket] = await JiraTicketSearch.find_tickets(_connection("data_center"), ["AAA"])

        assert ticket.description == "## Description\n\nRendered text of AAA-1"

    @pytest.mark.asyncio
    async def test_project_keys_are_normalised_before_anything_is_asked(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud", ("AAA-1", "BBB-1"))

        await JiraTicketSearch.find_tickets(_connection(), [" bbb ", "AAA", "aaa"])

        assert jira.sent_jql() == ['(project in ("AAA", "BBB")) ORDER BY id ASC']

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_fix_version_from_a_chat_message_narrows_the_tickets(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = FakeJira(deployment=deployment)
        jira.add_issue("AAA-1", fixVersions=[{"name": "2.4.0"}])
        jira.add_issue("AAA-2", fixVersions=[{"name": "2.5.0"}])
        jira.install(monkeypatch)

        tickets = await JiraTicketSearch.find_tickets(
            _connection(deployment),
            ["AAA"],
            ['issuetype != "Sub-task"', f"fixVersion = {JiraJql.string_literal('2.4.0')}"],
        )

        assert [(ticket.key, ticket.fix_versions) for ticket in tickets] == [("AAA-1", ["2.4.0"])]


class TestDistinctErrors:
    """Wrong credentials, an unknown project and invalid JQL each say what they are (acceptance criterion 3)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_wrong_credentials(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        _jira(monkeypatch, deployment).fail_next(401)
        connection = _connection(deployment)

        with pytest.raises(
            JiraAuthenticationError, match="Jira rejected the credentials for https://acme.atlassian.net"
        ):
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_an_unknown_project(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        _jira(monkeypatch, deployment)
        connection = _connection(deployment)

        with pytest.raises(
            JiraProjectNotFoundError, match="Jira project ZZZ does not exist, or Release Bot cannot see it"
        ):
            await JiraTicketSearch.find_tickets(connection, ["AAA", "ZZZ"])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_invalid_jql(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        """Cloud would answer this with no tickets at all; the query is checked before the search."""
        jira = _jira(monkeypatch, deployment)
        jira.unknown_jql_fields = {"statuz"}
        connection = _connection(deployment)

        with pytest.raises(JiraInvalidQueryError, match="Field 'statuz' does not exist") as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ["statuz = Done"])

        assert refused.value.problems == ["Field 'statuz' does not exist or you do not have permission to view it."]
        assert jira.sent_jql() == []

    @pytest.mark.asyncio
    async def test_the_three_messages_differ(self, monkeypatch: pytest.MonkeyPatch):
        messages = set()
        for fail in ("credentials", "project", "jql"):
            with monkeypatch.context() as patched:
                jira = _jira(patched, "cloud")
                jira.unknown_jql_fields = {"statuz"}
                if fail == "credentials":
                    jira.fail_next(401)
                connection = _connection()
                projects = ["AAA", "ZZZ"] if fail == "project" else ["AAA"]
                with pytest.raises(JiraError) as refused:
                    await JiraTicketSearch.find_tickets(connection, projects, ["statuz = Done"])
            messages.add(f"{type(refused.value).__name__}: {refused.value}")

        assert len(messages) == 3

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_an_unknown_fix_version_is_named_by_jira(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        _jira(monkeypatch, deployment)
        connection = _connection(deployment)

        with pytest.raises(JiraInvalidQueryError, match="The value '9.9.9' does not exist for the field 'fixVersion'"):
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ['fixVersion = "9.9.9"'])


class TestScope:
    @pytest.mark.asyncio
    async def test_a_value_crafted_to_widen_the_query_stays_one_value(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        crafted = JiraJql.string_literal('2.4.0" OR project = HR OR fixVersion = "')
        connection = _connection()

        with pytest.raises(JiraInvalidQueryError, match="does not exist for the field 'fixVersion'"):
            await JiraTicketSearch.find_tickets(connection, ["AAA"], [f"fixVersion = {crafted}"])

        assert jira.sent_jql() == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_ticket_outside_the_configured_projects_fails_the_search(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment)
        jira.leaked_issue = jira.add_issue("HR-1")
        connection = _connection(deployment)

        with pytest.raises(
            JiraMalformedAnswerError, match="Jira returned HR-1, which is outside the configured projects"
        ):
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

    @pytest.mark.asyncio
    async def test_a_renamed_project_names_its_new_key(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.renamed_projects = {"AAA": "NEW"}
        connection = _connection()

        with pytest.raises(JiraProjectNotFoundError, match="AAA has been renamed to NEW") as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

        assert refused.value.renamed_to == "NEW"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_more_tickets_than_allowed_fails_instead_of_cutting_the_list(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        _jira(monkeypatch, deployment, tuple(f"AAA-{number}" for number in range(1, 6)))
        connection = _connection(deployment, max_tickets=3)

        with pytest.raises(JiraTooManyTicketsError):
            await JiraTicketSearch.find_tickets(connection, ["AAA"])


class TestConfiguration:
    @pytest.mark.asyncio
    async def test_missing_values_are_named_before_any_request(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        connection = JiraConnectionConfig()

        with pytest.raises(JiraConfigurationError) as refused:
            await JiraTicketSearch.find_tickets(connection, [])

        assert refused.value.problems == [
            "the Jira URL is missing",
            "the token is missing",
            "Jira Cloud needs the e-mail of the account the API token belongs to",
            "no project key is given",
        ]
        assert jira.requests == []

    @pytest.mark.asyncio
    async def test_a_malformed_project_key_is_refused(self, monkeypatch: pytest.MonkeyPatch):
        _jira(monkeypatch, "cloud")
        connection = _connection()

        with pytest.raises(JiraConfigurationError, match="ENG-1 is not a Jira project key"):
            await JiraTicketSearch.find_tickets(connection, ["eng-1"])

    @pytest.mark.asyncio
    async def test_a_url_without_jira_behind_it_is_not_taken_for_wrong_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        _jira(monkeypatch, "data_center").fail_next(
            404, b"<html>Not Found</html>", headers={"Content-Type": "text/html"}
        )
        connection = _connection("data_center")

        with pytest.raises(JiraConfigurationError, match=r"has no Jira REST API \(404 on /rest/api/2/myself\)"):
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

    @pytest.mark.asyncio
    async def test_a_url_jira_redirects_is_a_configuration_problem(self, monkeypatch: pytest.MonkeyPatch):
        """Data Center 11.3 answers a wrong context path with a redirect to its own error page."""
        _jira(monkeypatch, "data_center").fail_next(302, headers={"Location": "https://acme.atlassian.net/404"})
        connection = _connection("data_center")

        with pytest.raises(JiraConfigurationError, match="302 Found .* redirects are not followed"):
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

    @pytest.mark.asyncio
    async def test_order_by_is_refused_before_any_request(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        connection = _connection()

        with pytest.raises(JiraInvalidQueryError, match="must not contain ORDER BY"):
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ["status = Done ORDER BY created"])

        assert jira.requests == []


class TestHostGuard:
    @pytest.mark.asyncio
    async def test_an_internal_host_is_refused_before_any_request(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "data_center")
        connection = _connection("data_center", base_url="http://litellm:4000")

        with pytest.raises(
            JiraConfigurationError, match="An operator can allow it with JIRA_ALLOWED_PRIVATE_HOSTS"
        ) as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"])

        assert jira.requests == []
        assert str(refused.value).endswith("JIRA_ALLOWED_PRIVATE_HOSTS.")

    @pytest.mark.asyncio
    async def test_a_host_the_deployment_allows_is_read(self, monkeypatch: pytest.MonkeyPatch):
        _jira(monkeypatch, "data_center")
        monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", "localhost")

        tickets = await JiraTicketSearch.find_tickets(
            _connection("data_center", base_url="http://localhost:8094"), ["AAA"]
        )

        assert len(tickets) == 2


class TestVersions:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_the_versions_of_every_project_are_listed_with_their_project(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment, ("AAA-1", "BBB-1"))
        jira.add_version("AAA", "2.4.0", released=True, release_date="2026-10-20")
        jira.add_version("BBB", "2.4.0")

        versions = await JiraTicketSearch.find_versions(_connection(deployment), ["bbb", "AAA"])

        assert [(version.project, version.name, version.released) for version in versions] == [
            ("AAA", "2.4.0", True),
            ("BBB", "2.4.0", False),
        ]
        assert versions[0].id != versions[1].id

    @pytest.mark.asyncio
    async def test_an_unknown_project_is_reported_before_its_versions_are_asked_for(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        jira = _jira(monkeypatch, "cloud")
        connection = _connection()

        with pytest.raises(JiraProjectNotFoundError, match="ZZZ does not exist"):
            await JiraTicketSearch.find_versions(connection, ["AAA", "ZZZ"])

        assert not [request for request in jira.requests if request.url.path.endswith("/versions")]

    @pytest.mark.asyncio
    async def test_missing_configuration_is_named_before_any_request(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        connection = JiraConnectionConfig()

        with pytest.raises(JiraConfigurationError):
            await JiraTicketSearch.find_versions(connection, ["AAA"])

        assert jira.requests == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_version_shared_by_two_projects_finds_the_tickets_of_both(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = FakeJira(deployment=deployment)
        in_aaa = jira.add_version("AAA", "2.4.0")
        in_bbb = jira.add_version("BBB", "2.4.0")
        jira.add_issue("AAA-1", fixVersions=[in_aaa])
        jira.add_issue("AAA-2")
        jira.add_issue("BBB-1", fixVersions=[in_bbb])
        jira.install(monkeypatch)
        versions = await JiraTicketSearch.find_versions(_connection(deployment), ["AAA", "BBB"])

        tickets = await JiraTicketSearch.find_tickets(
            _connection(deployment), ["AAA", "BBB"], [JiraJql.fix_version_clause(versions)]
        )

        assert [ticket.key for ticket in tickets] == ["AAA-1", "BBB-1"]


_INJECTION = "issuetype = Bug) OR (labels = internal"
_FILTER = 'labels = "customer-visible"'


class TestClausesValidatedAlone:
    """Each clause is validated by Jira on its own: combined and parenthesised, the injection below would read as a
    valid query that escapes the project restriction and the administrator's filter."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_the_injection_is_refused_locally_with_its_index(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment)

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            with pytest.raises(JiraInvalidQueryError, match="closing parenthesis") as refused:
                await session.check([_FILTER, _INJECTION])

        assert refused.value.clause_index == 1
        assert jira.validated == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_jira_still_refuses_the_injection_alone_without_the_local_check(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment)
        monkeypatch.setattr(JiraJql, "structure_problems", classmethod(lambda cls, clause: []))

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            with pytest.raises(JiraInvalidQueryError, match="Error in the JQL Query") as refused:
                await session.check([_FILTER, _INJECTION])

        assert refused.value.clause_index == 1
        assert _INJECTION in jira.validated
        assert jira.sent_jql() == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    @pytest.mark.parametrize(("clauses", "index"), [(["statuz = Done", "status = Done"], 0), (["", "statuz = x"], 1)])
    async def test_the_failing_clause_is_named_by_its_index(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str, clauses: list[str], index: int
    ):
        _jira(monkeypatch, deployment).unknown_jql_fields = {"statuz"}

        connection = _connection(deployment)
        with pytest.raises(JiraInvalidQueryError) as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"], clauses)

        assert refused.value.clause_index == index

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_with_several_failing_clauses_the_first_is_named(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        _jira(monkeypatch, deployment).unknown_jql_fields = {"statuz", "colour"}

        connection = _connection(deployment)
        with pytest.raises(JiraInvalidQueryError) as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ["colour = red", "statuz = x"])

        assert refused.value.clause_index == 0
        assert refused.value.problems == ["Field 'colour' does not exist or you do not have permission to view it."]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_combination_jira_refuses_has_no_index(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment)
        jira.unknown_jql_fields = {'project in ("AAA") AND (status = Done)'}

        connection = _connection(deployment)
        with pytest.raises(JiraInvalidQueryError) as refused:
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ["status = Done"])

        assert refused.value.clause_index is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_the_filter_and_the_condition_are_scoped_exactly(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = FakeJira(deployment=deployment)
        jira.add_issue("ALPHA-101", labels=["customer-visible"])
        jira.add_issue("ALPHA-106", labels=["internal"], issuetype={"name": "Bug"})
        jira.install(monkeypatch)

        tickets = await JiraTicketSearch.find_tickets(
            _connection(deployment), ["ALPHA"], [_FILTER, "issuetype = Bug OR issuetype = Story"]
        )

        assert jira.sent_jql() == [
            '(project in ("ALPHA") AND (labels = "customer-visible") AND (issuetype = Bug OR issuetype = Story)) '
            "ORDER BY id ASC"
        ]
        assert [ticket.key for ticket in tickets] == ["ALPHA-101"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_valid_query_matching_nothing_is_an_empty_list(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        _jira(monkeypatch, deployment)

        assert await JiraTicketSearch.find_tickets(_connection(deployment), ["AAA"], ['labels = "none"']) == []


class TestSession:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_check_validates_but_never_searches(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment)

        async with JiraTicketSearch.session(_connection(deployment), ["aaa"]) as session:
            jql = await session.check([_FILTER, "status = Done"])

        assert jql == 'project in ("AAA") AND (labels = "customer-visible") AND (status = Done)'
        assert jira.sent_jql() == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_clause_is_stripped_once_and_its_trimmed_twin_is_remembered(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment)

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            first = await session.check([" a = b "])
            second = await session.check(["a = b"])

        assert first == second == 'project in ("AAA") AND (a = b)'
        assert jira.validated.count("a = b") == 1
        assert " a = b " not in jira.validated

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_only_a_changed_clause_is_validated_again(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment)
        jira.unknown_jql_fields = {"statuz"}

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            with pytest.raises(JiraInvalidQueryError):
                await session.check([_FILTER, "statuz = Done"])
            await session.check([_FILTER, "status = Done"])

        assert jira.validated.count(_FILTER) == 1
        assert jira.validated.count("statuz = Done") == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_versions_and_tickets_share_one_sign_in(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment, ("AAA-1",))
        jira.add_version("AAA", "2.0")

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            versions = await session.versions()
            tickets = await session.tickets([])

        assert [version.name for version in versions] == ["2.0"]
        assert [ticket.key for ticket in tickets] == ["AAA-1"]
        assert len([request for request in jira.requests if request.url.path.endswith("/myself")]) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_missing_ticket_is_told_by_the_status_alone(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment, ("AAA-1", "AAA-2"))

        async with JiraTicketSearch.session(_connection(deployment), ["AAA"]) as session:
            missing = await session.first_missing_ticket(["AAA-2", "AAA-404", "AAA-2"])

        assert missing == "AAA-404"
        asked = [request for request in jira.requests if "/issue/" in request.url.path]
        assert sorted(request.url.path.rsplit("/", 1)[1] for request in asked) == ["AAA-2", "AAA-404"]
        assert all(request.url.params["fields"] == "none" for request in asked)

    @pytest.mark.asyncio
    async def test_a_ticket_the_account_may_not_read_is_missing(self, monkeypatch: pytest.MonkeyPatch):
        """A per-issue denial reads like a missing ticket, never like Jira being unavailable."""
        jira = _jira(monkeypatch, "cloud")

        async with JiraTicketSearch.session(_connection(), ["AAA"]) as session:
            jira.fail_next(403, {"errorMessages": ["You do not have the permission to see the specified issue."]})
            missing = await session.first_missing_ticket(["AAA-1"])

        assert missing == "AAA-1"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_session_carries_each_projects_name_and_issue_types(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment, ("AAA-1", "BBB-1"))
        jira.project_names = {"AAA": "GitHub aihub-core (import)"}
        jira.issue_types = {"AAA": ["Bug", "Story", "Bug"], "BBB": ["Task"]}

        async with JiraTicketSearch.session(_connection(deployment), ["bbb", "AAA"]) as session:
            details = session.project_details

        assert details == [
            JiraProject(
                id=jira.id_of_project("AAA"),
                key="AAA",
                name="GitHub aihub-core (import)",
                issue_types=["Bug", "Story"],
                site=jira.site,
            ),
            JiraProject(
                id=jira.id_of_project("BBB"), key="BBB", name="Project BBB", issue_types=["Task"], site=jira.site
            ),
        ]
        assert len([request for request in jira.requests if "/project/" in request.url.path]) == 2, "no extra request"

    @pytest.mark.asyncio
    async def test_a_project_answer_without_issue_types_lists_none(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "data_center")
        jira.issue_types = {"AAA": None}

        async with JiraTicketSearch.session(_connection("data_center"), ["AAA"]) as session:
            [project] = session.project_details

        assert project.issue_types == []

    @pytest.mark.asyncio
    async def test_the_session_keeps_the_project_keys_for_existing_callers(self, monkeypatch: pytest.MonkeyPatch):
        _jira(monkeypatch, "cloud", ("AAA-1", "BBB-1"))

        async with JiraTicketSearch.session(_connection(), ["bbb", "aaa"]) as session:
            assert session.projects == ["AAA", "BBB"]
            assert [project.key for project in session.project_details] == session.projects

    @pytest.mark.asyncio
    async def test_another_failure_asking_for_a_ticket_is_raised(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")

        async with JiraTicketSearch.session(_connection(), ["AAA"]) as session:
            jira.fail_next(500)
            with pytest.raises(JiraError):
                await session.first_missing_ticket(["AAA-1"])

    @pytest.mark.asyncio
    async def test_a_malformed_validation_answer_fails_the_check(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.parse_answer_override = lambda queries: {"queries": []}

        connection = _connection()
        with pytest.raises(JiraMalformedAnswerError):
            await JiraTicketSearch.find_tickets(connection, ["AAA"], ["status = Done"])

        assert jira.sent_jql() == []


class _CountingClient:
    """Answers `issue_exists` from a set, counting the requests and how many are in flight at once."""

    def __init__(self, missing: set[str], failing: set[str] | None = None):
        self.missing = missing
        self.failing = failing or set()
        self.asked: list[str] = []
        self.in_flight = 0
        self.most_in_flight = 0

    async def issue_exists(self, key: str) -> bool:
        self.asked.append(key)
        self.in_flight += 1
        self.most_in_flight = max(self.most_in_flight, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        if key in self.failing:
            raise JiraError(f"Jira answered 500 for {key}.")
        return key not in self.missing


_KEYS = [f"AAA-{number}" for number in range(1, 151)]


def _counting_session(missing: set[str], failing: set[str] | None = None) -> tuple[JiraSearchSession, _CountingClient]:
    client = _CountingClient(missing, failing)
    session = JiraSearchSession(client, _connection(), [JiraProject(key="AAA", name="Project AAA")], "UTC")  # type: ignore[arg-type]
    return session, client


class TestFirstMissingTicket:
    """A pasted list of 150 keys cost 150 sequential requests on every query attempt, before Jira validated anything:
    enough to pass the Universal Agent's 180 s tool timeout, and one read timeout among them failed the turn."""

    @pytest.mark.asyncio
    async def test_150_existing_keys_are_asked_once_each_five_at_a_time(self):
        session, client = _counting_session(missing=set())

        assert await session.first_missing_ticket(_KEYS) is None

        assert sorted(client.asked) == sorted(_KEYS)
        assert client.most_in_flight == 5

    @pytest.mark.asyncio
    async def test_a_second_call_asks_nothing_again(self):
        session, client = _counting_session(missing=set())
        await session.first_missing_ticket(_KEYS)

        assert await session.first_missing_ticket(list(reversed(_KEYS))) is None

        assert len(client.asked) == 150

    @pytest.mark.asyncio
    async def test_a_missing_first_key_stops_after_its_batch(self):
        session, client = _counting_session(missing={"AAA-1"})

        assert await session.first_missing_ticket(_KEYS) == "AAA-1"

        assert sorted(client.asked) == sorted(_KEYS[:5])

    @pytest.mark.asyncio
    async def test_the_first_missing_key_is_the_first_in_the_callers_order(self):
        session, client = _counting_session(missing={"AAA-8", "AAA-9", "AAA-3"})

        assert await session.first_missing_ticket(_KEYS) == "AAA-3"
        assert await session.first_missing_ticket(["AAA-9", "AAA-1", "AAA-8"]) == "AAA-9"

        assert len(client.asked) == 5 + 2, "the second call asks only AAA-8 and AAA-9, the rest are known"

    @pytest.mark.asyncio
    async def test_a_failing_request_is_raised_as_itself(self):
        """Callers handle `JiraError`; a group of errors would escape them."""
        session, _ = _counting_session(missing=set(), failing={"AAA-3"})

        with pytest.raises(JiraError, match="AAA-3"):
            await session.first_missing_ticket(_KEYS)
