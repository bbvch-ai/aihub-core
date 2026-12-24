"""Field names as models write them, what has to be loaded for each, and the values a ticket has."""

import re
from datetime import date

import pytest
from swiss_ai_hub.core.jira import JiraPerson, JiraTicketField

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T


@pytest.mark.parametrize(
    ("asked", "groups"),
    [
        (None, []),
        ("fix version", ["fix_version"]),
        (["Components", "issue-type"], ["component", "type"]),
        (["open/done"], ["open_or_done"]),
        (["created", "resolved"], ["month_created", "month_resolved"]),
        (["status", "Status", ""], ["status"]),
    ],
)
def test_groups_take_plain_spellings_and_a_single_string(asked: list[str] | str | None, groups: list[str]):
    assert JiraFieldName.groups(asked) == groups


def test_columns_leave_out_what_every_row_shows():
    assert JiraFieldName.columns(["key", "Title", "status", "fix version", "labels", "created date"]) == [
        JiraFieldName.FIX_VERSION,
        JiraFieldName.LABEL,
        JiraFieldName.CREATED,
    ]
    assert JiraFieldName.columns("epic") == [JiraFieldName.PARENT]


@pytest.mark.parametrize(
    ("asked", "sort"),
    [("due date", "due"), ("rank", "rank"), ("backlog order", "rank"), (None, None), ("", None)],
)
def test_a_list_is_sorted_by_a_date_or_by_the_backlog(asked: str | None, sort: str | None):
    assert JiraFieldName.sorting(asked) == sort


def test_only_a_parent_of_the_epic_level_is_an_epic():
    story, epic = T.parent("ENG-5", "Log in", level=0), T.parent("ENG-1", "Checkout", level=1)
    tickets = [T.ticket(f"ENG-{number}", parent=parent) for number, parent in ((7, story), (8, epic), (9, None))]

    assert JiraFieldName.EPIC.values_of(tickets) == [[], ["ENG-1 Checkout"], []]
    assert [JiraFieldName.PARENT.cell(ticket) for ticket in tickets] == ["ENG-5 Log in", "ENG-1 Checkout", "-"]
    for value in ("eng-1", "Checkout", "ENG-1 Checkout"):
        assert JiraFieldName.EPIC.spelled(value, ["ENG-1 Checkout", "ENG-2 Search"]) == {"ENG-1 Checkout"}


@pytest.mark.parametrize(
    ("ask", "message"),
    [
        (
            lambda: JiraFieldName.groups(["colour", "type"]),
            "group_by cannot be colour. It can be: project, type, status",
        ),
        (lambda: JiraFieldName.groups(["type", "status", "label"]), "at most 2 fields. Make one call per pair"),
        (
            lambda: JiraFieldName.columns("colour"),
            "columns cannot be colour. It can be: priority, resolution, assignee, reporter, labels, components, "
            "fix_versions, created, updated, resolved, due, parent. Nothing was read.",
        ),
        (
            lambda: JiraFieldName.sorting("priority"),
            "sort_by cannot be priority. It can be: created, updated, resolved, due, rank. Nothing was read.",
        ),
        (lambda: JiraFieldName.share_field("sprint"), "share_of cannot be sprint."),
    ],
)
def test_an_unknown_name_lists_the_valid_ones(ask, message: str):
    with pytest.raises(JiraCallRefusedError, match=re.escape(message)):
        ask()


def test_only_the_field_needed_is_loaded_and_another_one_raises():
    ticket = T.ticket("ENG-1", [], status=T.DONE)

    for field in JiraFieldName:
        if field in (JiraFieldName.TITLE, JiraFieldName.DESCRIPTION, JiraFieldName.RANK):
            continue
        if field.ticket_field in (None, JiraTicketField.STATUS):
            assert isinstance(field.cell(ticket), str)
        else:
            with pytest.raises(LookupError):
                field.cell(ticket)


def test_values_and_cells():
    ticket = T.ticket(
        "ENG-1",
        status=T.ODD,
        issue_type="Bug",
        priority=None,
        labels=["a", "b"],
        created=T.at("2026-08-01T10:15"),
        resolved=None,
        due=date(2026, 9, 1),
        assignee=T.NAMELESS,
        reporter=None,
    )

    cells = {field: field.cell(ticket) for field in JiraFieldName if field.ticket_field in ticket.values}
    assert cells == {
        "type": "Bug",
        "status": "Odd",
        "open_or_done": "unknown",
        "priority": "-",
        "label": "a, b",
        "assignee": "unknown",
        "reporter": "-",
        "month_created": "2026-08",
        "month_resolved": "-",
        "created": "2026-08-01 10:15",
        "resolved": "-",
        "due": "2026-09-01",
    }
    assert JiraFieldName.PROJECT.cell(ticket) == "ENG"


def test_two_people_with_one_name_are_two_values():
    twin = JiraPerson(id="acc-9", name="Anna Meier")
    tickets = [T.ticket(f"ENG-{n}", assignee=who) for n, who in enumerate([T.ANNA_MEIER, twin, T.JAN, None])]

    assert JiraFieldName.ASSIGNEE.values_of(tickets) == [
        ["Anna Meier (account acc-1)"],
        ["Anna Meier (account acc-9)"],
        ["Jan Bär"],
        [],
    ]


@pytest.mark.parametrize(
    ("field", "value", "there", "spelled"),
    [
        ("status", "done", ["Done", "To Do"], {"Done"}),
        ("fix_version", "2.12", ["v2.12", "v2.13"], {"v2.12"}),
        ("fix_version", "V2.12", ["2.12", "v2.12"], {"v2.12"}),
        ("label", "x", ["vx"], set()),
    ],
)
def test_a_value_is_read_as_jira_writes_it(field: str, value: str, there: list[str], spelled: set[str]):
    assert JiraFieldName(field).spelled(value, there) == spelled


def test_the_fields_a_condition_names():
    condition = '"Fix Version/s" = 1.0 AND NOT (statusCategory = Done) AND sprint = 3 AND labels = "type = Bug"'

    assert JiraFieldName.selected_by(condition) == {"fix_version", "open_or_done", "label"}
