"""#1951's acceptance criteria against a real Jira Cloud site and a real Jira Data Center. Read-only.

Each edition is configured by an env file with ``JIRA_URL``, ``JIRA_DEPLOYMENT``, ``JIRA_EMAIL`` and ``JIRA_TOKEN``,
the format the pipeline's seed tool reads; an edition whose file is missing is skipped. Seed both sites first with
``packages/pipeline/playground/jira_seed`` (projects ENG and SD, including ``--bulk 120`` in ENG, so a search spans
more than one page of 100). Run from ``packages/core``:

    JIRA_LIVE_ENV_FILES=~/.jira-seed/cloud.env,~/.jira-seed/dc11.env \
        uv run pytest -m integration swiss_ai_hub/core/jira/tests/integration
"""

import os
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from dotenv import dotenv_values

from swiss_ai_hub.core.jira.jira_authentication_error import JiraAuthenticationError
from swiss_ai_hub.core.jira.jira_client import JiraClient
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField
from swiss_ai_hub.core.jira.jira_custom_field_kind import JiraCustomFieldKind
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_jql import JiraJql
from swiss_ai_hub.core.jira.jira_project_not_found_error import JiraProjectNotFoundError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_part import JiraTicketPart
from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch

_INJECTION = "issuetype = Bug) OR (labels = internal"

_DEFAULT_ENV_FILES = "~/.jira-seed/cloud.env,~/.jira-seed/dc11.env"
_PROJECTS = ["ENG", "SD"]
_SEEDED = 'labels = "aihub-seed"'
_MOST = 2_000


def _env_files() -> list[Path]:
    listed = os.environ.get("JIRA_LIVE_ENV_FILES", _DEFAULT_ENV_FILES)
    return [Path(path.strip()).expanduser() for path in listed.split(",") if path.strip()]


@pytest.fixture(params=_env_files(), ids=lambda path: path.stem)
def connection(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> JiraConnectionConfig:
    """Read with dotenv_values, never into os.environ, so the token reaches nothing but the connection."""
    if not request.param.exists():
        pytest.skip(f"{request.param} not found")
    env = dotenv_values(request.param)
    monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", urlsplit(env["JIRA_URL"]).hostname or "")
    return JiraConnectionConfig(
        base_url=env["JIRA_URL"],
        deployment=env.get("JIRA_DEPLOYMENT") or "cloud",
        email=env.get("JIRA_EMAIL") or "",
        api_token=env["JIRA_TOKEN"],
    )


async def _jira_project(connection: JiraConnectionConfig, key: str) -> dict:
    """Jira's own project answer, asked outside the client under test."""
    cloud = connection.deployment == "cloud"
    async with httpx.AsyncClient(
        base_url=f"{connection.base_url.rstrip('/')}/",
        auth=httpx.BasicAuth(connection.email, connection.api_token) if cloud else None,
        headers={} if cloud else {"Authorization": f"Bearer {connection.api_token}"},
    ) as http:
        return (await http.get(f"rest/api/2/project/{key}")).json()


async def _board_backlog(connection: JiraConnectionConfig, board: int) -> list[str]:
    """The keys of a board's backlog in the board's own order, asked outside the client under test."""
    keys: list[str] = []
    params: dict[str, str | int] = {"maxResults": 100, "fields": "status"}
    async with httpx.AsyncClient(
        base_url=f"{connection.base_url.rstrip('/')}/", auth=httpx.BasicAuth(connection.email, connection.api_token)
    ) as http:
        while True:
            page = (await http.get(f"rest/software/1.0/board/{board}/backlog", params=params)).json()
            keys += [issue["key"] for issue in page["issues"]]
            if page.get("isLast") or not page.get("nextPageToken"):
                return keys
            params["nextPageToken"] = page["nextPageToken"]


async def _jira_count(connection: JiraConnectionConfig, jql: str) -> int:
    """Jira's own count, asked outside the client under test."""
    cloud = connection.deployment == "cloud"
    async with httpx.AsyncClient(
        base_url=f"{connection.base_url.rstrip('/')}/",
        auth=httpx.BasicAuth(connection.email, connection.api_token) if cloud else None,
        headers={} if cloud else {"Authorization": f"Bearer {connection.api_token}"},
    ) as http:
        if cloud:
            return (await http.post("rest/api/3/search/approximate-count", json={"jql": jql})).json()["count"]
        return (await http.get("rest/api/2/search", params={"jql": jql, "maxResults": 0})).json()["total"]


@pytest.mark.asyncio
async def test_every_matching_ticket_is_returned_across_pages(connection: JiraConnectionConfig):
    tickets = await JiraTicketSearch.find_tickets(connection, _PROJECTS, [_SEEDED])

    assert len(tickets) > connection.page_size, "seed more than one page of tickets first (see the module docstring)"
    assert len({ticket.key for ticket in tickets}) == len(tickets)
    assert len(tickets) == await _jira_count(connection, f'project in ("ENG", "SD") AND {_SEEDED}')


@pytest.mark.asyncio
async def test_small_pages_add_up_to_the_same_tickets(connection: JiraConnectionConfig):
    small_pages = connection.model_copy(update={"page_size": 7})
    pages = []
    async with JiraClient.connect(small_pages) as client:
        async for page in client.search(JiraJql.compose(_PROJECTS, [_SEEDED]), JiraTicket.FIELDS):
            pages.append(page)

    assert len(pages) > 1
    assert sum(len(page) for page in pages) == len(
        await JiraTicketSearch.find_tickets(connection, _PROJECTS, [_SEEDED])
    )


@pytest.mark.asyncio
async def test_descriptions_are_readable_text(connection: JiraConnectionConfig):
    [ticket] = await JiraTicketSearch.find_tickets(connection, ["ENG"], ['labels = "aihub-case-rich-formatting"'])

    assert ticket.description.startswith("## Steps to reproduce\n\n1. Open the login page")
    assert "| Browser | Firefox 131 |" in ticket.description
    assert '"type"' not in ticket.description


@pytest.mark.asyncio
async def test_a_fix_version_returns_its_tickets_with_their_components(connection: JiraConnectionConfig):
    version = JiraJql.string_literal("1.0")
    tickets = await JiraTicketSearch.find_tickets(connection, _PROJECTS, [_SEEDED, f"fixVersion = {version}"])

    assert {ticket.project for ticket in tickets} == {"ENG", "SD"}
    assert all(ticket.fix_versions == ["1.0"] and ticket.components == ["API", "Frontend"] for ticket in tickets)
    assert {ticket.status_category for ticket in tickets} <= {"new", "indeterminate", "done"}


@pytest.mark.asyncio
async def test_wrong_credentials_unknown_project_and_invalid_jql_each_say_what_they_are(
    connection: JiraConnectionConfig,
):
    wrong_token = connection.model_copy(update={"api_token": "wrong-token"})
    with pytest.raises(JiraAuthenticationError) as wrong_credentials:
        await JiraTicketSearch.find_tickets(wrong_token, _PROJECTS)
    with pytest.raises(JiraProjectNotFoundError) as unknown_project:
        await JiraTicketSearch.find_tickets(connection, ["ENG", "ZZZ"])
    with pytest.raises(JiraInvalidQueryError) as invalid_jql:
        await JiraTicketSearch.find_tickets(connection, _PROJECTS, ["statuz = Done"])

    assert unknown_project.value.project_key == "ZZZ"
    assert invalid_jql.value.problems == ["Field 'statuz' does not exist or you do not have permission to view it."]
    assert invalid_jql.value.clause_index == 0
    assert len({str(wrong_credentials.value), str(unknown_project.value), str(invalid_jql.value)}) == 3
    assert connection.api_token not in str(wrong_credentials.value)


@pytest.mark.asyncio
async def test_the_versions_of_both_projects_are_listed(connection: JiraConnectionConfig):
    versions = await JiraTicketSearch.find_versions(connection, _PROJECTS)

    assert {version.project for version in versions} == {"ENG", "SD"}
    assert {"1.0", "2.0"} <= {version.name for version in versions if version.project == "ENG"}


@pytest.mark.asyncio
async def test_each_project_carries_its_name_and_the_issue_types_its_tickets_use(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        details = {project.key: project for project in session.project_details}
        tickets = await session.tickets([_SEEDED])

    for key in _PROJECTS:
        answer = await _jira_project(connection, key)
        assert details[key].name == answer["name"]
        assert set(details[key].issue_types) == {issue_type["name"] for issue_type in answer["issueTypes"]}
    assert all(ticket.issue_type in details[ticket.project].issue_types for ticket in tickets)


@pytest.mark.asyncio
async def test_a_release_found_by_its_version_id_returns_every_ticket(connection: JiraConnectionConfig):
    """Release 2.0 is seeded with `seed --release 2.0` and spans more than one page of 100."""
    versions = [
        version for version in await JiraTicketSearch.find_versions(connection, _PROJECTS) if version.name == "2.0"
    ]

    tickets = await JiraTicketSearch.find_tickets(
        connection, _PROJECTS, ['labels = "aihub-case-release"', JiraJql.fix_version_clause(versions)]
    )

    assert len(tickets) == 120
    assert {ticket.issue_type for ticket in tickets} >= {"Bug", "Story", "Task"}


@pytest.mark.asyncio
async def test_jira_itself_refuses_the_injection_alone(connection: JiraConnectionConfig):
    """The local check refuses it first; this proves Jira would too, so the protection does not rest on it alone."""
    async with JiraClient.connect(connection) as client:
        [problems] = await client.jql_problems([_INJECTION])

    assert problems


@pytest.mark.asyncio
async def test_the_injection_in_the_condition_never_searches(
    connection: JiraConnectionConfig, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(JiraJql, "structure_problems", classmethod(lambda cls, clause: []))

    with pytest.raises(JiraInvalidQueryError) as refused:
        await JiraTicketSearch.find_tickets(connection, _PROJECTS, [_SEEDED, _INJECTION])

    assert refused.value.clause_index == 1


@pytest.mark.asyncio
async def test_cloud_answers_each_query_asked_on_its_own(connection: JiraConnectionConfig):
    """One query per request, so no result can be read as another query's; Jira may still normalise the text it
    repeats, here a line break and double spaces, which only warns."""
    if connection.deployment != "cloud":
        pytest.skip("Data Center validates through its search endpoint")
    async with JiraClient.connect(connection) as client:
        problems = await client.jql_problems(['issuetype = Bug\n  AND  labels = "aihub-seed"', "statuz = Done"])

    assert len(problems) == 2
    assert problems[0] == []
    assert problems[1]


@pytest.mark.asyncio
async def test_a_nested_quoted_function_condition_searches(connection: JiraConnectionConfig):
    condition = '(issuetype = Bug OR issuetype = Story) AND summary !~ "zzz (never)" AND created <= endOfDay()'

    tickets = await JiraTicketSearch.find_tickets(connection, _PROJECTS, [_SEEDED, condition])

    assert tickets
    assert {ticket.issue_type for ticket in tickets} <= {"Bug", "Story"}


@pytest.mark.asyncio
async def test_the_filter_holds_against_a_top_level_or_in_the_condition(connection: JiraConnectionConfig):
    """ENG has Bugs and Stories of other cases (second-bug, metadata), and SD has its own rich-formatting Bug; only
    the one ENG ticket matching the filter may come back."""
    tickets = await JiraTicketSearch.find_tickets(
        connection, ["ENG"], ['labels = "aihub-case-rich-formatting"', "issuetype = Bug OR issuetype = Story"]
    )

    assert [ticket.project for ticket in tickets] == ["ENG"]
    assert all("aihub-case-rich-formatting" in ticket.labels for ticket in tickets)


@pytest.mark.asyncio
async def test_an_invalid_filter_is_named_as_the_first_clause(connection: JiraConnectionConfig):
    with pytest.raises(JiraInvalidQueryError) as refused:
        await JiraTicketSearch.find_tickets(connection, _PROJECTS, ["statuz = Done", "issuetype = Bug"])

    assert refused.value.clause_index == 0


@pytest.mark.asyncio
async def test_overviews_hold_every_ticket_with_only_the_fields_asked_for(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        overviews = await session.overviews([_SEEDED], [JiraTicketField.STATUS, JiraTicketField.CREATED], limit=_MOST)
        bare = await session.overviews([_SEEDED], [], limit=_MOST)
        tickets = await session.tickets([_SEEDED])
        statuses = {status.id: status for status in await session.statuses()}

    assert [overview.key for overview in overviews] == [ticket.key for ticket in tickets]
    assert [overview.done for overview in overviews] == [ticket.done for ticket in tickets]
    assert [(overview.key, overview.url) for overview in bare] == [(ticket.key, ticket.url) for ticket in tickets]
    assert all(overview.status == statuses[overview.status.id] for overview in overviews if overview.status)
    assert all(overview.created and overview.created.tzinfo == session.time_zone for overview in overviews)


@pytest.mark.asyncio
async def test_people_are_found_by_name_and_their_tickets_by_id(connection: JiraConnectionConfig):
    """Deactivated accounts are never found, so not everyone on a ticket must be."""
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        tickets = await session.overviews([], [JiraTicketField.ASSIGNEE], limit=_MOST)
        assigned = {ticket.assignee for ticket in tickets if ticket.assignee and ticket.assignee.name}
        found = {person for one in assigned for person in (await session.people_named(one.name))[0]} & assigned
        assert found, "assign a seeded ticket to an active account first"
        for person in found:
            chosen = f"assignee in ({JiraJql.string_literal(person.id)})"
            by_jira = await session.overviews([chosen], [], limit=_MOST)
            assert len(by_jira) == sum(ticket.assignee == person for ticket in tickets)


@pytest.mark.asyncio
async def test_the_changes_read_agree_with_jiras_own_search_by_who_changed_the_status(
    connection: JiraConnectionConfig,
):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        tickets = await session.overviews([], [], limit=_MOST, changes=JiraTicketField.STATUS)
        authors = {entry.author for ticket in tickets for entry in ticket.history if entry.author}
        assert authors, "change the status of a seeded ticket first"
        for author in authors:
            by_jira = f"status changed by {JiraJql.string_literal(author.id)}"
            expected = {ticket.key for ticket in await session.overviews([by_jira], [], limit=_MOST)}

            assert {t.key for t in tickets if any(entry.author == author for entry in t.history)} == expected


@pytest.mark.asyncio
async def test_a_whole_history_holds_the_changes_of_one_field(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        by_field = await session.overviews([], [], limit=_MOST, changes=JiraTicketField.STATUS)
        whole = await session.overviews([], [], limit=_MOST, changes="any")

    for ticket, everything in zip(by_field, whole, strict=True):
        assert everything.history == sorted(everything.history, key=lambda entry: entry.created, reverse=True)
        assert [entry.id for entry in ticket.history] == [
            entry.id
            for entry in everything.history
            if any(change.ticket_field is JiraTicketField.STATUS for change in entry.changes)
        ]


@pytest.mark.asyncio
async def test_whole_tickets_are_read_with_every_part(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        keys = [ticket.key for ticket in await session.overviews([_SEEDED], [], limit=_MOST)][:20]
        tickets = await session.details([*keys, "ENG-999999"], [_SEEDED], list(JiraTicketPart))
        default = await session.details(keys, [_SEEDED], [])

    assert {ticket.key for ticket in tickets} == set(keys)
    assert all(len(ticket.comments or []) == ticket.comment_count for ticket in tickets)
    assert all(ticket.related is not None and ticket.history is not None for ticket in tickets)
    assert all((ticket.comments, ticket.related, ticket.history) == (None, None, None) for ticket in default)


@pytest.mark.asyncio
async def test_a_picture_shown_in_a_ticket_is_read(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, _PROJECTS) as session:
        found = await session.overviews(["attachments IS NOT EMPTY"], [], limit=_MOST)
        tickets = await session.details([ticket.key for ticket in found], [], [JiraTicketPart.COMMENTS])
        shown = [(ticket, picture) for ticket in tickets for picture in ticket.pictures if picture.is_readable_picture]
        if not shown:
            pytest.skip("no ticket shows a picture")
        for ticket, picture in shown:
            assert len(await session.picture(ticket, picture.id)) == picture.size


@pytest.mark.asyncio
async def test_the_backlog_order_is_the_one_of_the_board(connection: JiraConnectionConfig):
    """Board 1 is the scrum board of ENG. A board can leave a ticket out, so the order of the shared ones counts."""
    if connection.deployment != "cloud":
        pytest.skip("the board number is that of the Cloud test site")
    board = await _board_backlog(connection, board=1)
    async with JiraTicketSearch.session(connection, ["ENG"]) as session:
        ranked = [ticket.key for ticket in await session.overviews([], [], limit=_MOST, ranked=True)]
        by_key = [ticket.key for ticket in await session.overviews([], [], limit=_MOST)]

    assert len(board) > connection.page_size
    assert set(board) <= set(ranked)
    assert [key for key in ranked if key in set(board)] == board
    assert sorted(ranked) == sorted(by_key)
    assert ranked != by_key


@pytest.mark.asyncio
async def test_a_jira_that_cannot_sort_the_query_says_so(connection: JiraConnectionConfig):
    """What the check of the backlog order relies on: an unknown order is a problem, not a query without results."""
    async with JiraClient.connect(connection) as client:
        problems = await client.jql_problems(
            ["(project = ENG) ORDER BY Rankk ASC, key ASC", client.in_order("project = ENG", ranked=True)]
        )

    assert problems[0]
    assert problems[1] == []


@pytest.mark.asyncio
async def test_the_parents_read_are_the_epics_with_their_tickets(connection: JiraConnectionConfig):
    if connection.deployment != "cloud":
        pytest.skip("Data Center ties a ticket to its epic with a custom field")
    async with JiraTicketSearch.session(connection, ["PZ"]) as session:
        tickets = await session.overviews([], [JiraTicketField.PARENT, JiraTicketField.SUMMARY], limit=_MOST)
        summary_of = {ticket.key: ticket.summary for ticket in tickets}
        epics = {ticket.parent for ticket in tickets if ticket.parent and ticket.parent.level == 1}
        assert epics
        for epic in epics:
            assert (epic.issue_type, epic.summary, epic.in_permitted_project) == ("Epic", summary_of[epic.key], True)
            children = await session.overviews([f"parent = {epic.key}"], [], limit=_MOST)
            assert {child.key for child in children} == {
                ticket.key for ticket in tickets if ticket.parent and ticket.parent.key == epic.key
            }


@pytest.mark.asyncio
async def test_releases_carry_their_dates_and_agree_with_jiras_own_overdue_flag(connection: JiraConnectionConfig):
    """Jira sends the flag only for some versions, and by its own day, so only a flag that is set is compared."""
    if connection.deployment != "cloud":
        pytest.skip("PZ is a project of the Cloud test site")
    async with JiraTicketSearch.session(connection, ["PZ"]) as session:
        versions = {version.id: version for version in await session.versions()}
        today = datetime.now(session.time_zone).date()
    async with JiraClient.connect(connection) as client:
        flagged = {answer["id"] for answer in await client.project_versions("PZ") if answer.get("overdue")}

    assert flagged
    assert flagged == {version.id for version in versions.values() if version.is_overdue(today)}


async def _agile_fields(session: JiraSearchSession) -> tuple[JiraCustomField, JiraCustomField, JiraCustomField]:
    """The sprint field, the number field "Story Points" and the field of team-managed projects."""
    fields = await session.custom_fields()
    [sprint] = [field for field in fields if field.kind is JiraCustomFieldKind.SPRINT]
    [points] = [field for field in fields if field.stored_name == "Story Points"]
    [estimate] = [field for field in fields if field.type == "com.pyxis.greenhopper.jira:jsw-story-points"]
    return sprint, points, estimate


@pytest.mark.asyncio
async def test_the_custom_fields_of_the_site_are_read_with_their_kinds(connection: JiraConnectionConfig):
    if connection.deployment != "cloud":
        pytest.skip("the fields are those of the Cloud test site")
    async with JiraTicketSearch.session(connection, ["ENG"]) as session:
        sprint, points, estimate = await _agile_fields(session)
        readable = [field for field in await session.custom_fields() if field.kind is not None]
        found = await session.overviews([], [], limit=_MOST, custom_fields=readable)
        by_id = await session.overviews([f"{points.jql} > 0"], [], limit=_MOST, custom_fields=[points])

    assert (sprint.stored_name, points.kind, estimate.kind) == ("Sprint", "number", "number")
    assert points.is_called("story points")
    assert {kind for field in readable if (kind := field.kind)} == set(JiraCustomFieldKind)
    assert {ticket.key: ticket.custom_value(points) for ticket in by_id} == {
        ticket.key: value for ticket in found if (value := ticket.custom_value(points)) is not None
    }


@pytest.mark.asyncio
async def test_sprints_and_story_points_are_read_from_the_tickets(connection: JiraConnectionConfig):
    """Sprints 71 (closed) and 72 (active) of ENG are test data made for this; one ticket was carried over."""
    if connection.deployment != "cloud":
        pytest.skip("the sprints are those of the Cloud test site")
    async with JiraTicketSearch.session(connection, ["ENG"]) as session:
        sprint, points, estimate = await _agile_fields(session)
        asked = [sprint, points, estimate]
        tickets = await session.overviews(["sprint in (71, 72)"], [], limit=_MOST, custom_fields=asked)
        whole = await session.details([ticket.key for ticket in tickets], [], [], custom_fields=asked)

    assert {t.key: ([s.id for s in t.custom_value(sprint)], t.custom_value(points)) for t in tickets} == {
        "ENG-294": ([71], Decimal(3)),
        "ENG-295": ([71], Decimal(5)),
        "ENG-296": ([71, 72], Decimal(8)),
        "ENG-297": ([72], Decimal(2)),
        "ENG-298": ([72], Decimal(1)),
        "ENG-299": ([72], None),
    }
    assert all(ticket.custom_value(estimate) is None for ticket in tickets)
    assert [ticket.overview.custom_values for ticket in whole] == [ticket.custom_values for ticket in tickets]
    sprints = {found.id: found for ticket in tickets for found in ticket.custom_value(sprint)}
    first, second = sprints[71], sprints[72]
    assert (first.goal, second.goal) == (
        "Invoices can be exported",
        "The start page loads in under a second, and the login page is tidy",
    )
    assert (first.start.date(), first.end.date()) == (date(2026, 12, 7), date(2026, 12, 18))
    assert (second.start.date(), second.end.date()) == (date(2026, 12, 21), date(2027, 1, 8))
    assert first.state == "closed"
    assert first.completed.date() == date(2026, 12, 24)


@pytest.mark.asyncio
async def test_a_team_managed_project_has_its_points_in_the_other_field(connection: JiraConnectionConfig):
    if connection.deployment != "cloud":
        pytest.skip("PZ is a project of the Cloud test site")
    async with JiraTicketSearch.session(connection, ["PZ"]) as session:
        _, points, estimate = await _agile_fields(session)
        tickets = await session.overviews([], [], limit=_MOST, custom_fields=[points, estimate])

    assert not [ticket.key for ticket in tickets if ticket.custom_value(points) is not None]
    assert sum(ticket.custom_value(estimate) or 0 for ticket in tickets) > 0


@pytest.mark.asyncio
async def test_a_project_tells_the_site_its_tickets_are_at(connection: JiraConnectionConfig):
    async with JiraTicketSearch.session(connection, ["ENG"]) as session:
        site = session.site
        [ticket] = await session.overviews(["key = ENG-1"], [], limit=1)

    assert ticket.url == f"{site}/browse/ENG-1"
