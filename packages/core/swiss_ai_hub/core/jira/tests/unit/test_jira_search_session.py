"""Selecting tickets with only the fields and changes a question needs, and the people of a selection.

Data Center is simulated from its API description only; no server was available to check it against.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_error import JiraError
from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_project import JiraProject
from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch
from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira

_EDITIONS = ["cloud", "data_center"]
_ANNA = {"accountId": "a-1", "name": "ameier", "displayName": "Anna Meier"}
_JAN = {"accountId": "j-1", "name": "jkunz", "displayName": "Jan Kunz"}
_FILTER = "labels = x"


@pytest.fixture(autouse=True)
def _no_internal_host_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", "")


@pytest.fixture(params=_EDITIONS)
def jira(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    return _fake(monkeypatch, request.param)


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    return _fake(monkeypatch, "cloud")


def _fake(monkeypatch: pytest.MonkeyPatch, deployment: str) -> FakeJira:
    jira = FakeJira(deployment=deployment, page_size=2)
    jira.projects = {"AAA", "BBB"}
    jira.install(monkeypatch)
    return jira


@asynccontextmanager
async def _session(jira: FakeJira) -> AsyncIterator[JiraSearchSession]:
    connection = JiraConnectionConfig(
        base_url=jira.site, deployment=jira.deployment, email="bot@acme.test", api_token="s3cret-token"
    )
    async with JiraTicketSearch.session(connection, ["AAA"]) as session:
        jira.requests.clear()
        yield session


def _searches(jira: FakeJira) -> list[dict[str, str]]:
    found = [dict(request.url.params) for request in jira.requests if "/search" in request.url.path]
    return [params for params in found if params.get("maxResults") != "0"]


def _person_id(jira: FakeJira, person: dict[str, str]) -> str:
    return person["accountId"] if jira.deployment == "cloud" else person["name"]


class TestOverviews:
    @pytest.mark.asyncio
    async def test_only_the_fields_named_are_asked_for_and_loaded(self, jira: FakeJira):
        jira.add_issue("AAA-2", labels=["x"], status={"name": "Closed"})
        jira.add_issue("AAA-1", labels=["x"], assignee=_ANNA)
        jira.add_issue("AAA-3")
        fields = [JiraTicketField.STATUS, JiraTicketField.ASSIGNEE]

        async with _session(jira) as session:
            tickets = await session.overviews([_FILTER], fields, limit=10)

        assert [ticket.key for ticket in tickets] == ["AAA-1", "AAA-2"]
        assert [ticket.done for ticket in tickets] == [False, True]
        assert tickets[0].assignee == JiraPerson(id=_person_id(jira, _ANNA), name="Anna Meier")
        assert {params["fields"] for params in _searches(jira)} == {"status,assignee"}
        assert all("expand" not in params for params in _searches(jira))
        with pytest.raises(LookupError):
            _ = tickets[0].summary

    @pytest.mark.asyncio
    async def test_no_field_at_all_still_returns_the_keys(self, jira: FakeJira):
        jira.add_issue("AAA-1")

        async with _session(jira) as session:
            [ticket] = await session.overviews([], [], limit=10)

        assert (ticket.key, ticket.project, ticket.values) == ("AAA-1", "AAA", {})
        assert ticket.url == f"{jira.site}/browse/AAA-1"

    @pytest.mark.asyncio
    async def test_times_are_in_the_zone_of_the_accounts_profile(self, jira: FakeJira):
        jira.add_issue("AAA-1", created="2026-01-05T09:30:00.000+0000", updated="2026-07-05T09:30:00.000+0000")

        async with _session(jira) as session:
            [ticket] = await session.overviews([], [JiraTicketField.CREATED, JiraTicketField.UPDATED], limit=10)

            assert session.time_zone == ZoneInfo("Europe/Zurich")
        assert ticket.created is not None and ticket.created.hour == 10
        assert ticket.updated is not None and ticket.updated.hour == 11

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("zone", "problem"),
        [
            ("Mars/Olympus", "Mars/Olympus is not known here"),
            (None, "does not name the time zone"),
            ("", "does not name the time zone"),
        ],
    )
    async def test_a_zone_missing_or_unknown_stops_only_what_needs_it(
        self, cloud: FakeJira, zone: str | None, problem: str
    ):
        cloud.account["timeZone"] = zone
        cloud.add_issue("AAA-1")

        async with _session(cloud) as session:
            assert len(await session.tickets([])) == 1
            with pytest.raises(JiraMalformedAnswerError, match=problem):
                await session.overviews([], [], limit=10)

    @pytest.mark.asyncio
    async def test_an_empty_first_page_hides_no_ticket_and_no_person(self, cloud: FakeJira):
        cloud.empty_first_page = True
        for number in (1, 2, 3):
            cloud.add_issue(f"AAA-{number}", assignee=_ANNA)

        async with _session(cloud) as session:
            assert len(await session.overviews([], [], limit=10)) == 3
            assert await session.people([], "assignee") == [JiraPerson(id="a-1", name="Anna Meier")]

    @pytest.mark.asyncio
    async def test_the_limit_counts_tickets_before_any_history_is_asked_for(self, cloud: FakeJira):
        for number in (1, 2, 3):
            cloud.add_issue(f"AAA-{number}")

        async with _session(cloud) as session:
            with pytest.raises(JiraTooManyTicketsError):
                await session.overviews([], [], limit=2, changes="any")

        assert not [request for request in cloud.requests if "changelog" in request.url.path]

    @pytest.mark.asyncio
    async def test_a_ticket_outside_the_projects_fails_the_read(self, jira: FakeJira):
        jira.leaked_issue = jira.add_issue("BBB-1")

        async with _session(jira) as session:
            with pytest.raises(JiraMalformedAnswerError, match="outside the configured projects"):
                await session.overviews([], [JiraTicketField.STATUS], limit=10)


class TestKeys:
    @pytest.mark.asyncio
    async def test_keys_narrow_the_scope_and_never_widen_it(self, jira: FakeJira):
        jira.add_issue("AAA-1", labels=["x"])
        jira.add_issue("AAA-2")
        jira.add_issue("AAA-3", labels=["x"])
        jira.add_issue("BBB-1", labels=["x"])

        async with _session(jira) as session:
            tickets = await session.overviews([_FILTER], [], limit=10, keys=["AAA-1", "AAA-2", "BBB-1"])

        assert [ticket.key for ticket in tickets] == ["AAA-1"]
        assert all('project in ("AAA") AND (labels = x) AND (key in (' in params["jql"] for params in _searches(jira))

    @pytest.mark.asyncio
    async def test_a_key_that_does_not_exist_is_dropped(self, jira: FakeJira):
        jira.add_issue("AAA-1")

        async with _session(jira) as session:
            tickets = await session.overviews([], [], limit=10, keys=["AAA-1", "AAA-99"])

        assert [ticket.key for ticket in tickets] == ["AAA-1"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("keys", [[], ["AAA-98", "AAA-99"]])
    async def test_no_key_that_exists_finds_nothing_and_searches_nothing(self, jira: FakeJira, keys: list[str]):
        jira.add_issue("AAA-1")

        async with _session(jira) as session:
            assert await session.overviews([], [], limit=10, keys=keys) == []

        assert _searches(jira) == []

    @pytest.mark.asyncio
    async def test_a_key_cannot_carry_a_condition(self, jira: FakeJira):
        jira.add_issue("AAA-1")

        async with _session(jira) as session:
            assert await session.overviews([], [], limit=10, keys=['AAA-9") OR project = ("BBB']) == []

    @pytest.mark.asyncio
    async def test_a_wrong_filter_is_not_mistaken_for_a_missing_key(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.unknown_jql_fields = {"statuz"}

        async with _session(jira) as session:
            with pytest.raises(JiraInvalidQueryError) as refused:
                await session.overviews(["statuz = 1"], [], limit=10, keys=["AAA-1"])

        assert refused.value.clause_index == 0


class TestChanges:
    @pytest.mark.asyncio
    async def test_each_ticket_carries_the_changes_of_one_field(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.add_issue("AAA-2")
        jira.add_change(
            "AAA-1", "2026-01-05T23:30:00.000+0000", _JAN, ("status", "To Do", "Done"), ("resolution", "", "Fixed")
        )
        jira.add_change("AAA-1", "2026-07-05T23:30:00.000+0000", _ANNA, ("status", "Done", "To Do"))
        jira.add_change("AAA-2", "2026-07-05T08:00:00.000+0000", _ANNA, ("assignee", "", "Jan Kunz"))

        async with _session(jira) as session:
            changed, other = await session.overviews([], [], limit=10, changes=JiraTicketField.STATUS)

        assert [entry.author.name for entry in changed.history if entry.author] == ["Anna Meier", "Jan Kunz"]
        assert [[change.text for change in entry.changes] for entry in changed.history] == [
            ["status: Done → To Do"],
            ["status: To Do → Done"],
        ]
        assert changed.history[0].changes[0].new_id == "1"
        assert changed.history[0].created == datetime(2026, 7, 6, 1, 30, tzinfo=ZoneInfo("Europe/Zurich"))
        assert changed.history[1].created == datetime(2026, 1, 6, 0, 30, tzinfo=ZoneInfo("Europe/Zurich"))
        assert other.history == []

    @pytest.mark.asyncio
    async def test_any_reads_every_field(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.add_change("AAA-1", "2026-07-05T08:00:00.000+0000", _ANNA, ("Rank", "", "lower"))
        jira.add_change(
            "AAA-1", "2026-07-05T08:00:00.000+0000", _ANNA, ("Link", "", "blocks"), ("Fix Version", "", "2")
        )

        async with _session(jira) as session:
            [ticket] = await session.overviews([], [], limit=10, changes="any")

        [entry] = ticket.history
        assert [change.ticket_field for change in entry.changes] == [None, JiraTicketField.FIX_VERSIONS]

    @pytest.mark.asyncio
    async def test_cloud_is_asked_for_the_changed_field_alone(self, cloud: FakeJira):
        cloud.add_issue("AAA-1")

        async with _session(cloud) as session:
            await session.overviews([], [], limit=10, changes=JiraTicketField.FIX_VERSIONS)
            await session.overviews([], [], limit=10, changes="any")

        bodies = [json.loads(request.content) for request in cloud.requests if "changelog" in request.url.path]
        assert [body.get("fieldIds") for body in bodies] == [["fixVersions"], None]
        assert all("expand" not in params for params in _searches(cloud))

    @pytest.mark.asyncio
    async def test_without_changes_no_history_is_asked_for_or_readable(self, jira: FakeJira):
        jira.add_issue("AAA-1")

        async with _session(jira) as session:
            [ticket] = await session.overviews([], [], limit=10)

        with pytest.raises(LookupError, match="was not loaded"):
            _ = ticket.history

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "field", [JiraTicketField.CREATED, JiraTicketField.UPDATED, JiraTicketField.RESOLVED, JiraTicketField.PARENT]
    )
    async def test_a_field_without_a_history_is_refused(self, cloud: FakeJira, field: JiraTicketField):
        async with _session(cloud) as session:
            with pytest.raises(ValueError, match=f"no changes of {field.value}"):
                await session.overviews([], [], limit=10, changes=field)

        assert cloud.requests == []

    @pytest.mark.asyncio
    async def test_a_history_jira_does_not_hand_out_whole_gives_no_tickets(self, monkeypatch: pytest.MonkeyPatch):
        jira = _fake(monkeypatch, "data_center")
        jira.add_issue("AAA-1")
        jira.history_entries_in_a_search = jira.history_entries_of_an_issue = 0
        jira.add_change("AAA-1", "2026-07-05T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))

        async with _session(jira) as session:
            with pytest.raises(JiraError, match="only part of the change history"):
                await session.overviews([], [], limit=10, changes="any")


class TestParent:
    @pytest.mark.asyncio
    async def test_the_epic_comes_with_the_search_and_is_never_asked_for(self, cloud: FakeJira):
        cloud.add_issue("BBB-1", summary="Outside", issuetype={"name": "Epic", "hierarchyLevel": 1})
        cloud.add_issue("AAA-1", parent=cloud.embedded("BBB-1"))
        cloud.add_issue("AAA-2")

        async with _session(cloud) as session:
            child, orphan = await session.overviews([], [JiraTicketField.PARENT], limit=10)

        assert child.parent is not None and orphan.parent is None
        assert (child.parent.key, child.parent.summary, child.parent.level) == ("BBB-1", "Outside", 1)
        assert child.parent.in_permitted_project is False
        assert [params["fields"] for params in _searches(cloud)] == ["parent"]
        assert not [request for request in cloud.requests if "BBB-1" in str(request.url)]


class TestBacklogOrder:
    @staticmethod
    def _backlog(jira: FakeJira) -> None:
        for number in range(1, 7):
            jira.add_issue(f"AAA-{number}", labels=[] if number == 3 else ["x"])
        jira.add_issue("BBB-1", labels=["x"])
        jira.backlog = ["AAA-5", "BBB-1", "AAA-2", "AAA-3", "AAA-6"]

    @pytest.mark.asyncio
    async def test_jiras_order_is_kept_over_several_pages(self, jira: FakeJira):
        """AAA-1 and AAA-4 share the last rank, so the key decides."""
        self._backlog(jira)

        async with _session(jira) as session:
            tickets = await session.overviews([_FILTER], [], limit=10, ranked=True, changes="any")

        assert [ticket.key for ticket in tickets] == ["AAA-5", "AAA-2", "AAA-6", "AAA-1", "AAA-4"]
        assert len(_searches(jira)) == 3
        assert all(params["jql"].endswith(") ORDER BY Rank ASC, key ASC") for params in _searches(jira))

    @pytest.mark.asyncio
    async def test_every_other_search_is_still_ordered_by_id(self, jira: FakeJira):
        self._backlog(jira)

        async with _session(jira) as session:
            tickets = await session.overviews([_FILTER], [], limit=10)
            await session.tickets([_FILTER])
            await session.people([_FILTER], "assignee")
            await session.details(["AAA-1"], [_FILTER], [])

        assert [ticket.key for ticket in tickets] == ["AAA-1", "AAA-2", "AAA-4", "AAA-5", "AAA-6"]
        assert all(params["jql"].endswith(") ORDER BY id ASC") for params in _searches(jira))
        assert not [jql for jql in jira.validated if "ORDER BY" in jql]

    @pytest.mark.asyncio
    async def test_the_sorted_query_is_validated_before_it_is_searched(self, jira: FakeJira):
        """Cloud answers a query it cannot sort with no tickets."""
        self._backlog(jira)
        jira.has_backlog_order = False

        async with _session(jira) as session:
            with pytest.raises(JiraInvalidQueryError) as refused:
                await session.overviews([_FILTER], [], limit=10, ranked=True)

        assert (refused.value.only_backlog_order, refused.value.clause_index) == (True, None)
        assert _searches(jira) == []

    @pytest.mark.asyncio
    async def test_a_wrong_condition_is_not_taken_for_a_missing_order(self, jira: FakeJira):
        jira.unknown_jql_fields = {"statuz"}

        async with _session(jira) as session:
            with pytest.raises(JiraInvalidQueryError) as refused:
                await session.overviews(["statuz = 1"], [], limit=10, ranked=True)

        assert (refused.value.only_backlog_order, refused.value.clause_index) == (False, 0)

    @pytest.mark.asyncio
    async def test_more_tickets_than_the_limit_are_refused_not_cut(self, jira: FakeJira):
        self._backlog(jira)

        async with _session(jira) as session:
            with pytest.raises(JiraTooManyTicketsError):
                await session.overviews([_FILTER], [], limit=4, ranked=True)


class TestAccountId:
    @pytest.mark.asyncio
    async def test_it_is_the_one_a_renamed_account_keeps_and_costs_no_request(self, jira: FakeJira):
        async with _session(jira) as session:
            opened = len(jira.requests)
            assert session.account_id == ("bot-1" if jira.deployment == "cloud" else "JIRAUSER10001")

        assert len(jira.requests) == opened

    @pytest.mark.asyncio
    async def test_data_center_without_a_key_gives_the_username(self, monkeypatch: pytest.MonkeyPatch):
        jira = _fake(monkeypatch, "data_center")
        del jira.account["key"]

        async with _session(jira) as session:
            assert session.account_id == "bot"

    @pytest.mark.asyncio
    async def test_an_account_without_an_id_stops_only_what_needs_it(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.account = {"displayName": "Release Bot", "timeZone": "Europe/Zurich"}

        async with _session(jira) as session:
            assert len(await session.overviews([], [], limit=10)) == 1
            with pytest.raises(JiraMalformedAnswerError, match="^Jira does not say which account signed in.$"):
                _ = session.account_id


class TestSite:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("deployment", "site"), [("cloud", "https://acme.atlassian.net"), ("data_center", "https://jira.acme.ch/jira")]
    )
    async def test_it_is_the_one_of_the_ticket_links_and_costs_no_request(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str, site: str
    ):
        jira = FakeJira(deployment=deployment, site=site)
        jira.add_issue("AAA-1")
        jira.install(monkeypatch)

        async with _session(jira) as session:
            opened = len(jira.requests)
            assert session.site == site
            assert len(jira.requests) == opened
            [ticket] = await session.overviews([], [], limit=10)

        assert ticket.url == f"{session.site}/browse/AAA-1"

    def test_a_jira_that_does_not_say_where_it_is_stops_nothing(self):
        assert JiraProject.from_answer({"key": "AAA", "name": "Project AAA"}, "AAA").site is None


class TestStatuses:
    @pytest.mark.asyncio
    async def test_the_list_is_asked_for_once(self, jira: FakeJira):
        async with _session(jira) as session:
            await session.statuses()
            statuses = await session.statuses()

        assert [status.name for status in statuses if status.done] == ["Done", "Closed", "Won't do"]
        assert len(jira.requests) == 1


class TestPeople:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("field", ["assignee", "reporter"])
    async def test_everyone_is_listed_in_several_rounds(self, jira: FakeJira, field: Any):
        """The first two tickets fill a page with one person, and tickets of nobody never hide the others."""
        for number, person in enumerate([None, _ANNA, _ANNA, None, _JAN], start=1):
            jira.add_issue(f"AAA-{number}", **{field: person})

        async with _session(jira) as session:
            people = await session.people([], field)

        assert people == [
            JiraPerson(id=_person_id(jira, _ANNA), name="Anna Meier"),
            JiraPerson(id=_person_id(jira, _JAN), name="Jan Kunz"),
        ]
        assert {params["fields"] for params in _searches(jira)} == {field}
        assert f"{field} IS NOT EMPTY" in _searches(jira)[0]["jql"]
        assert f'{field} not in ("' in _searches(jira)[1]["jql"]

    @pytest.mark.asyncio
    async def test_nobody_is_an_empty_list(self, jira: FakeJira):
        jira.add_issue("AAA-1", assignee=None)

        async with _session(jira) as session:
            assert await session.people([], "assignee") == []

    @pytest.mark.asyncio
    async def test_only_the_people_of_the_selection_are_listed(self, jira: FakeJira):
        jira.add_issue("AAA-1", assignee=_ANNA, labels=["x"])
        jira.add_issue("AAA-2", assignee=_JAN)
        jira.add_issue("BBB-1", assignee={**_JAN, "displayName": "Outside"}, labels=["x"])

        async with _session(jira) as session:
            people = await session.people([_FILTER], "assignee")

        assert [person.name for person in people or []] == ["Anna Meier"]

    @pytest.mark.asyncio
    async def test_two_people_of_one_name_stay_two(self, jira: FakeJira):
        jira.add_issue("AAA-1", assignee=_ANNA)
        jira.add_issue("AAA-2", assignee={**_ANNA, "accountId": "a-2", "name": "ameier2"})

        async with _session(jira) as session:
            people = await session.people([], "assignee")

        assert len({person.id for person in people or []}) == 2

    @pytest.mark.asyncio
    async def test_a_username_with_quotes_stays_one_value(self, monkeypatch: pytest.MonkeyPatch):
        jira = _fake(monkeypatch, "data_center")
        jira.add_issue("AAA-1", assignee={"name": 'o"neil\\x', "displayName": "Sean"})

        async with _session(jira) as session:
            people = await session.people([], "assignee")

        assert people == [JiraPerson(id='o"neil\\x', name="Sean")]
        assert '(assignee not in ("o\\"neil\\\\x"))' in jira.validated[-1]

    @pytest.mark.asyncio
    async def test_an_id_jira_rejects_gives_no_list(self, jira: FakeJira):
        jira.add_issue("AAA-1", assignee=_ANNA)
        jira.rejected_people = {_person_id(jira, _ANNA)}

        async with _session(jira) as session:
            assert await session.people([], "assignee") is None

    @pytest.mark.asyncio
    async def test_a_page_with_nobody_new_gives_no_list(self, jira: FakeJira):
        """A person without an id cannot be left out of the next round."""
        jira.add_issue("AAA-1", assignee={"displayName": "Automation"})

        async with _session(jira) as session:
            assert await session.people([], "assignee") is None

    @pytest.mark.asyncio
    async def test_too_many_rounds_give_no_list(self, jira: FakeJira, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(JiraSearchSession, "MOST_ROUNDS_FOR_PEOPLE", 2)
        jira.page_size = 1
        for number, person in enumerate([_ANNA, _JAN], start=1):
            jira.add_issue(f"AAA-{number}", assignee=person)

        async with _session(jira) as session:
            assert await session.people([], "assignee") is None

    @pytest.mark.asyncio
    async def test_an_invalid_query_is_not_read_as_nobody(self, jira: FakeJira):
        jira.unknown_jql_fields = {"statuz"}

        async with _session(jira) as session:
            with pytest.raises(JiraInvalidQueryError):
                await session.people(["statuz = 1"], "assignee")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("status", "gives_up"), [(414, True), (403, False)])
    async def test_a_query_too_long_for_jira_gives_no_list_and_other_errors_are_raised(
        self, cloud: FakeJira, monkeypatch: pytest.MonkeyPatch, status: int, gives_up: bool
    ):
        cloud.add_issue("AAA-1", assignee=_ANNA)
        first_page = JiraSearchSession._page

        async def failing_second_round(session: JiraSearchSession, jql: str, field: str) -> list[dict[str, Any]]:
            if "not in" in jql:
                cloud.fail_next(status)
            return await first_page(session, jql, field)

        monkeypatch.setattr(JiraSearchSession, "_page", failing_second_round)
        async with _session(cloud) as session:
            if gives_up:
                assert await session.people([], "assignee") is None
            else:
                with pytest.raises(JiraRequestError):
                    await session.people([], "assignee")
