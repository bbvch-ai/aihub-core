import json
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swiss_ai_hub.core.jira.jira_error import JiraError
from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_status import JiraStatus
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_ticket_overview import JiraTicketOverview

_ZURICH = ZoneInfo("Europe/Zurich")
_RECORDED = Path(__file__).parent / "recorded"
_PROPERTY_OF = {
    JiraTicketField.ISSUE_TYPE: "issue_type",
    JiraTicketField.FIX_VERSIONS: "fix_versions",
    JiraTicketField.RESOLVED: "resolved",
    JiraTicketField.DUE: "due",
}


def _recorded(name: str, **fields: Any) -> dict[str, Any]:
    hit = json.loads((_RECORDED / f"{name}.json").read_text())
    hit["fields"].update(fields)
    return hit


def _epic(key: str, **issue_type: Any) -> dict[str, Any]:
    status = {"id": "3", "name": "In Progress", "statusCategory": {"key": "indeterminate", "name": "In Progress"}}
    issue_type = issue_type or {"name": "Epic", "hierarchyLevel": 1}
    return {"key": key, "fields": {"summary": "Checkout", "status": status, "issuetype": issue_type}}


class TestParent:
    def test_an_epic_of_another_project_has_its_title_and_the_mark(self):
        hit = _recorded("cloud_metadata", parent=_epic("PZ-1"))

        parent = JiraTicketOverview.from_search_hit(hit, [JiraTicketField.PARENT], _ZURICH, ["ENG"]).parent

        assert parent is not None
        assert (parent.key, parent.summary, parent.issue_type, parent.level) == ("PZ-1", "Checkout", "Epic", 1)
        assert parent.status is not None
        assert parent.status.done is False
        assert parent.in_permitted_project is False

    @pytest.mark.parametrize(
        ("issue_type", "level"),
        [({"name": "Story", "hierarchyLevel": 0}, 0), ({"name": "Story", "subtask": False}, None)],
    )
    def test_the_level_tells_an_epic_from_the_parent_of_a_sub_task(self, issue_type: dict[str, Any], level: int | None):
        """Data Center gives no level."""
        hit = _recorded("cloud_metadata", parent=_epic("ENG-2", **issue_type))

        parent = JiraTicketOverview.from_search_hit(hit, [JiraTicketField.PARENT], _ZURICH, ["ENG"]).parent

        assert parent is not None
        assert (parent.level, parent.in_permitted_project) == (level, True)


class TestLoaded:
    @pytest.mark.parametrize("edition", ["cloud", "data_center"])
    def test_the_fields_of_a_recorded_ticket(self, edition: str):
        hit = _recorded(
            f"{edition}_metadata",
            priority={"name": "High"},
            resolution={"name": "Fixed"},
            assignee={"accountId": "a-1", "name": "ameier", "displayName": "Anna Meier"},
            created="2026-01-05T09:30:00.000+0000",
            updated="2026-07-05T09:30:00.000+0000",
            resolutiondate="2026-07-04T22:30:00.000+0000",
            duedate="2026-07-10",
            parent=_epic("PZ-1"),
        )

        ticket = JiraTicketOverview.from_search_hit(hit, list(JiraTicketField), _ZURICH, ["ENG"])

        assert (ticket.issue_type, ticket.priority, ticket.resolution) == ("Story", "High", "Fixed")
        assert ticket.status == JiraStatus(
            id="3", name="In Progress", category="indeterminate", category_name="In Progress"
        )
        assert ticket.done is False
        assert ticket.components == ["API", "Frontend"]
        assert ticket.fix_versions == ["1.0"]
        assert ticket.labels == sorted(ticket.labels)
        assert ticket.assignee is not None
        assert ticket.assignee.name == "Anna Meier"
        assert ticket.created == datetime(2026, 1, 5, 10, 30, tzinfo=_ZURICH)
        assert ticket.updated is not None
        assert ticket.updated.hour == 11
        assert ticket.resolved is not None
        assert ticket.resolved.date() == date(2026, 7, 5)
        assert ticket.due == date(2026, 7, 10)
        assert ticket.parent is not None
        assert (ticket.parent.key, ticket.parent.level) == ("PZ-1", 1)
        assert ticket.description == "Checks the frontmatter fields."
        assert ticket.url.endswith(f"/browse/{ticket.key}")
        assert (ticket.project, ticket.number) == ("ENG", 20 if edition == "cloud" else 9)

    def test_values_jira_leaves_empty(self):
        hit = {"id": "1", "key": "AAA-1", "self": "https://acme.test/rest/api/2/issue/1", "fields": {}}

        ticket = JiraTicketOverview.from_search_hit(hit, list(JiraTicketField), _ZURICH, ["ENG"])

        states = [ticket.assignee, ticket.reporter, ticket.status, ticket.done, ticket.resolution]
        assert states == [None] * 5
        dates_and_parent = [ticket.created, ticket.updated, ticket.resolved, ticket.due, ticket.parent]
        assert dates_and_parent == [None] * 5
        assert (ticket.labels, ticket.components, ticket.fix_versions) == ([], [], [])
        assert (ticket.summary, ticket.description) == ("", "")

    def test_a_ticket_can_be_built_from_values(self):
        ticket = JiraTicketOverview(
            id="1",
            key="AAA-1",
            values={
                JiraTicketField.STATUS: JiraStatus(id="5", name="Closed", category="done"),
                JiraTicketField.REPORTER: JiraPerson(id="a-1", name="Anna Meier"),
                JiraTicketField.DUE: date(2026, 1, 1),
                JiraTicketField.ASSIGNEE: None,
            },
        )

        assert ticket.done is True
        assert ticket.reporter == JiraPerson(id="a-1", name="Anna Meier")
        assert ticket.due == date(2026, 1, 1)
        assert ticket.assignee is None


class TestNotLoaded:
    @pytest.mark.parametrize("field", list(JiraTicketField))
    def test_reading_a_field_that_was_not_loaded_raises(self, field: JiraTicketField):
        others = [other for other in JiraTicketField if other is not field]
        ticket = JiraTicketOverview.from_search_hit(_recorded("cloud_metadata"), others, _ZURICH, ["ENG"])

        name = _PROPERTY_OF.get(field, field.value)
        with pytest.raises(LookupError, match=f"field {field.value} of ENG-20 was not loaded") as raised:
            getattr(ticket, name)

        assert not isinstance(raised.value, JiraError)

    def test_done_needs_the_status(self):
        with pytest.raises(LookupError, match="field status"):
            _ = JiraTicketOverview(id="1", key="AAA-1").done

    def test_the_history_is_empty_only_when_it_was_loaded(self):
        never_changed = JiraTicketOverview(id="1", key="AAA-1", loaded_history=[])

        assert never_changed.history == []
        with pytest.raises(LookupError, match="change history of AAA-1 was not loaded"):
            _ = JiraTicketOverview(id="1", key="AAA-1").history

    def test_the_loaded_history_is_returned(self):
        entry = JiraHistoryEntry(id="1", created=datetime(2026, 1, 1, tzinfo=_ZURICH), changes=[])

        assert JiraTicketOverview(id="1", key="AAA-1", loaded_history=[entry]).history == [entry]
