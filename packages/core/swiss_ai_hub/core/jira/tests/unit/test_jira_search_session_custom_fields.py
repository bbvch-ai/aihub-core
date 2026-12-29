"""Which custom fields a session knows, and their values on tickets.

Data Center is simulated from its API description only; no server was available to check it against.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import pytest

from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField
from swiss_ai_hub.core.jira.jira_custom_field_kind import JiraCustomFieldKind
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira

_NUMBER = "com.atlassian.jira.plugin.system.customfieldtypes:float"
_SPRINT = "com.pyxis.greenhopper.jira:gh-sprint"


@pytest.fixture(params=["cloud", "data_center"])
def jira(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", "")
    jira = FakeJira(deployment=request.param, page_size=2)
    jira.projects = {"AAA", "BBB", "OUT"}
    points = jira.add_custom_field(10046, "Story Points", _NUMBER, "number")
    sprint = jira.add_custom_field(10020, "Sprint", _SPRINT, "array", "json")
    jira.add_issue("AAA-1", **{points: 3.0, sprint: [_sprint(jira, 71, "closed"), _sprint(jira, 72, "active")]})
    jira.add_issue("AAA-2", **{points: None, sprint: None})
    jira.add_issue("BBB-1")
    jira.install(monkeypatch)
    return jira


def _sprint(jira: FakeJira, sprint_id: int, state: str) -> dict[str, Any] | str:
    if jira.deployment == "cloud":
        return {"id": sprint_id, "name": f"Sprint {sprint_id}", "state": state, "boardId": 1}
    return f"…Sprint@1f[goal=<null>,id={sprint_id},name=Sprint {sprint_id},startDate=<null>,state={state.upper()}]"


@asynccontextmanager
async def _session(jira: FakeJira) -> AsyncIterator[JiraSearchSession]:
    connection = JiraConnectionConfig(
        base_url=jira.site, deployment=jira.deployment, email="bot@acme.test", api_token="s3cret-token"
    )
    async with JiraTicketSearch.session(connection, ["AAA", "BBB"]) as session:
        yield session


async def _field(session: JiraSearchSession, name: str) -> JiraCustomField:
    return next(field for field in await session.custom_fields() if field.is_called(name))


def _paths(jira: FakeJira) -> list[str]:
    return [request.url.path for request in jira.requests]


class TestCustomFields:
    @pytest.mark.asyncio
    async def test_the_list_is_asked_for_once_and_only_when_used(self, jira: FakeJira):
        async with _session(jira) as session:
            await session.overviews([], [JiraTicketField.STATUS], limit=10)
            await session.details(["AAA-1"], [], [])
            assert not [path for path in _paths(jira) if path.endswith("/field")]

            fields = [await session.custom_fields() for _ in range(2)][1]

        assert [field.id for field in fields] == ["customfield_10046", "customfield_10020"]
        assert [field.kind for field in fields] == [JiraCustomFieldKind.NUMBER, JiraCustomFieldKind.SPRINT]
        assert len([path for path in _paths(jira) if path.endswith("/rest/api/2/field")]) == 1

    @pytest.mark.asyncio
    async def test_a_field_of_an_outside_project_is_left_out_where_jira_says_so(self, jira: FakeJira):
        for number, project in ((1, "AAA"), (2, "BBB"), (3, "OUT")):
            jira.add_custom_field(number, "Effort", _NUMBER, "number", project=project)

        async with _session(jira) as session:
            found = {field.id: field.project for field in await session.custom_fields() if field.is_called("effort")}

        on_cloud = {"customfield_1": "AAA", "customfield_2": "BBB"}
        on_data_center = dict.fromkeys(["customfield_1", "customfield_2", "customfield_3"])
        assert found == (on_cloud if jira.deployment == "cloud" else on_data_center)

    @pytest.mark.asyncio
    async def test_a_field_of_a_project_template_is_left_out(self, jira: FakeJira):
        jira.add_custom_field(1, "Effort", _NUMBER, "number")
        jira.fields[-1]["scope"] = {"type": "TEMPLATE"}

        async with _session(jira) as session:
            assert "customfield_1" not in {field.id for field in await session.custom_fields()}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("missing", ["id", "name"])
    async def test_an_entry_without_id_or_name_does_not_cost_the_others(self, jira: FakeJira, missing: str):
        jira.add_custom_field(1, "Effort", _NUMBER, "number")
        del jira.fields[-1][missing]

        async with _session(jira) as session:
            fields = await session.custom_fields()

        assert [field.id for field in fields] == ["customfield_10046", "customfield_10020"]


class TestValues:
    @pytest.mark.asyncio
    async def test_overviews_carry_the_fields_asked_for(self, jira: FakeJira):
        async with _session(jira) as session:
            points, sprint = await _field(session, "Story Points"), await _field(session, "sprint")
            tickets = await session.overviews([], [JiraTicketField.STATUS], limit=10, custom_fields=[points, sprint])

        first, *others = tickets
        assert first.custom_value(points) == Decimal(3)
        assert [(s.id, s.state) for s in first.custom_value(sprint)] == [(71, "closed"), (72, "active")]
        assert [(t.custom_value(points), t.custom_value(sprint)) for t in others] == [(None, []), (None, [])]
        [fields] = {request.url.params["fields"] for request in jira.requests if "fields" in request.url.params}
        assert fields == "status,customfield_10046,customfield_10020"
        assert not [path for path in _paths(jira) if "/agile/" in path or "board" in path]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("condition", "found"),
        [
            ('sprint = "sprint 7"', ["AAA-1", "AAA-3"]),
            ('sprint = "Sprint 71"', ["AAA-1"]),
            ("cf[10020] in ('PRINT 72', \"nt 73\")", ["AAA-1", "AAA-3"]),
            ('"Sprint" != "Sprint 71"', ["AAA-3"]),
            ('sprint not in ("Sprint 73")', ["AAA-1"]),
            ("sprint = 72 AND labels is EMPTY", ["AAA-1"]),
            ("sprint = Later", []),
            ('sprint = "Sprint 71" OR type = Bug', ["AAA-1", "AAA-2", "AAA-3", "BBB-1"]),
        ],
    )
    async def test_the_fake_finds_sprints_by_part_of_their_name(self, jira: FakeJira, condition: str, found: list[str]):
        """As measured on Cloud: anywhere in the name, whatever the capitals, also a sprint without a ticket here."""
        jira.add_issue("AAA-3", customfield_10020=[_sprint(jira, 73, "future")])
        jira.sprints_without_tickets = [{"id": 80, "name": "ENG Later", "state": "future"}]

        async with _session(jira) as session:
            assert [ticket.key for ticket in await session.overviews([condition], [], limit=10)] == found
            with pytest.raises(JiraInvalidQueryError, match="Sprint with name 'Sprint 9' does not exist"):
                await session.overviews(['sprint = "Sprint 9"'], [], limit=10)

    @pytest.mark.asyncio
    async def test_a_field_that_was_not_loaded_raises(self, jira: FakeJira):
        async with _session(jira) as session:
            points, sprint = await _field(session, "Story Points"), await _field(session, "Sprint")
            tickets = await session.overviews([], [], limit=10, custom_fields=[points])
            [details] = await session.details(["AAA-1"], [], [])

        for ticket, field in ((tickets[0], sprint), (details.overview, points)):
            with pytest.raises(LookupError, match=f"{field.id} of AAA-1 was not loaded"):
                ticket.custom_value(field)

    @pytest.mark.asyncio
    async def test_a_whole_ticket_carries_them_beside_everything_else(self, jira: FakeJira):
        async with _session(jira) as session:
            points, sprint = await _field(session, "Story Points"), await _field(session, "Sprint")
            [ticket] = await session.details(["AAA-1"], [], [], custom_fields=[points, sprint])

        assert ticket.overview.custom_value(points) == Decimal(3)
        assert [sprint.name for sprint in ticket.overview.custom_value(sprint)] == ["Sprint 71", "Sprint 72"]
        assert (ticket.overview.summary, ticket.description) == (
            "Summary of AAA-1",
            "## Description\n\nRendered text of AAA-1",
        )

    @pytest.mark.asyncio
    async def test_an_unreadable_value_costs_only_that_field_of_that_ticket(self, jira: FakeJira):
        """One of the two sprints of AAA-1 is odd, so the field is: a list with the other one would look complete."""
        async with _session(jira) as session:
            points, sprint = await _field(session, "Story Points"), await _field(session, "Sprint")
            jira.hit_of("AAA-1")["fields"][sprint.id][1] = _sprint(jira, 72, "paused")
            jira.hit_of("AAA-2")["fields"][sprint.id] = [_sprint(jira, 71, "closed")]
            asked = [points, sprint]
            overviews = await session.overviews(['key in ("AAA-1", "AAA-2")'], [], limit=10, custom_fields=asked)
            details = await session.details(["AAA-1", "AAA-2"], [], [], custom_fields=asked)

        for bad, good in (overviews, [ticket.overview for ticket in details]):
            assert (bad.custom_value(points), bad.is_readable(points)) == (Decimal(3), True)
            assert (bad.is_readable(sprint), good.is_readable(sprint)) == (False, True)
            assert [found.id for found in good.custom_value(sprint)] == [71]
            with pytest.raises(JiraMalformedAnswerError, match=r"^AAA-1: .* field Sprint \(customfield_10020\)"):
                bad.custom_value(sprint)

    @pytest.mark.asyncio
    async def test_whether_a_field_that_was_not_loaded_is_readable_raises_too(self, jira: FakeJira):
        async with _session(jira) as session:
            points = await _field(session, "Story Points")
            [ticket, *_] = await session.overviews([], [], limit=10)

        with pytest.raises(LookupError, match="was not loaded"):
            ticket.is_readable(points)
