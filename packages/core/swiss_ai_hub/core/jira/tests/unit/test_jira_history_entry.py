from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField

_ZURICH = ZoneInfo("Europe/Zurich")
_ANNA = {"accountId": "a-1", "displayName": "Anna Meier"}


def _item(field: str = "status", old: str = "To Do", new: str = "Done", **more: Any) -> dict[str, Any]:
    return {"field": field, "from": "1", "fromString": old, "to": "3", "toString": new, **more}


def _entry(entry_id: str = "10", created: str | int = "2026-07-01T08:00:00.000+0000", *items: dict) -> dict[str, Any]:
    return {"id": entry_id, "created": created, "author": _ANNA, "items": list(items) or [_item(fieldId="status")]}


class TestEntry:
    def test_it_says_who_changed_what_from_what_to_what(self):
        entry = JiraHistoryEntry.from_answer(_entry(), _ZURICH)

        assert entry.author == JiraPerson(id="a-1", name="Anna Meier")
        [change] = entry.changes
        assert (change.ticket_field, change.old, change.new, change.old_id, change.new_id) == (
            JiraTicketField.STATUS,
            "To Do",
            "Done",
            "1",
            "3",
        )
        assert change.text == "status: To Do → Done"

    @pytest.mark.parametrize(
        ("created", "shown"),
        [
            ("2026-01-15T23:30:00.000+0000", "2026-01-16 00:30"),
            ("2026-07-15T23:30:00.000+0000", "2026-07-16 01:30"),
            (1768519800000, "2026-01-16 00:30"),
        ],
    )
    def test_the_time_is_in_the_accounts_zone_in_winter_and_in_summer(self, created: str | int, shown: str):
        entry = JiraHistoryEntry.from_answer(_entry(created=created), _ZURICH)

        assert entry.created.strftime("%Y-%m-%d %H:%M") == shown

    def test_a_change_without_an_author_is_read(self):
        assert JiraHistoryEntry.from_answer({**_entry(), "author": None}, _ZURICH).author is None


class TestChange:
    def test_a_long_value_is_only_named_as_changed(self):
        [short, long] = JiraHistoryEntry.from_answer(
            _entry("1", 0, _item("summary", "a" * 200, ""), _item("description", "", "b" * 201)), _ZURICH
        ).changes

        assert short.text == f"summary: {'a' * 200} → (empty)"
        assert long.text == "description: changed"

    @pytest.mark.parametrize(
        ("item", "field"),
        [
            (_item("Fix Version", fieldId="fixVersions", fieldtype="jira"), JiraTicketField.FIX_VERSIONS),
            (_item("Fix Version", fieldtype="jira"), JiraTicketField.FIX_VERSIONS),
            (_item("Component", fieldtype="jira"), JiraTicketField.COMPONENTS),
            (_item("duedate", fieldtype="jira"), JiraTicketField.DUE),
            (_item("Attachment", fieldId="attachment", fieldtype="jira"), None),
            (_item("Link", fieldtype="jira"), None),
            (_item("parent", fieldId="parent", fieldtype="jira"), None),
            (_item("priority", fieldtype="custom"), None),
        ],
    )
    def test_the_field_is_recognised_with_and_without_its_id(self, item: dict, field: JiraTicketField | None):
        [change] = JiraHistoryEntry.from_answer(_entry("1", 0, item), _ZURICH).changes

        assert change.ticket_field is field


class TestNewestFirst:
    def test_the_order_is_by_time_not_by_id(self):
        entries = JiraHistoryEntry.newest_first(
            [_entry("30", 1_000), _entry("20", 3_000), _entry("10", 2_000)], _ZURICH
        )

        assert [entry.id for entry in entries] == ["20", "10", "30"]

    def test_the_position_on_a_board_is_left_out(self):
        entries = JiraHistoryEntry.newest_first(
            [_entry("1", 0, _item("Rank")), _entry("2", 0, _item("Rank"), _item())], _ZURICH
        )

        assert [(entry.id, [change.field for change in entry.changes]) for entry in entries] == [("2", ["status"])]

    def test_one_field_can_be_kept(self):
        entries = JiraHistoryEntry.newest_first(
            [_entry("1", 0, _item(), _item("resolution")), _entry("2", 0, _item("assignee"))],
            _ZURICH,
            JiraTicketField.STATUS,
        )

        assert [(entry.id, [change.field for change in entry.changes]) for entry in entries] == [("1", ["status"])]

    def test_times_compare_with_an_aware_datetime(self):
        [entry] = JiraHistoryEntry.newest_first([_entry()], _ZURICH)

        assert entry.created == datetime(2026, 7, 1, 10, tzinfo=_ZURICH)
