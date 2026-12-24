"""Which other finished statuses a result names, so that "Done" is not taken for every finished ticket."""

import pytest
from pydantic import ValidationError
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(
    issue_types={"ENG": ["Bug", "Task"], "SD": ["Task", "Incident"]}, versions=["1.0", "1.0"], statuses=T.STATUSES
)
OTHERS = (
    "Of the finished statuses, this covers only Done. Other finished statuses in Jira: Closed, Won't do. For all "
    "of them, ask for finished tickets (open_or_done=done)."
)


@pytest.mark.parametrize(
    ("condition", "asked"),
    [
        ("status = Done", []),
        ("project = ENG AND status in (done)", []),
        ("status = 3", []),
        ("NOT status != Done", []),
        ("", ["Done"]),
        ("status = Done", [None, "Done"]),
        ('status in ("In Progress", Done)', []),
    ],
)
def test_the_other_finished_statuses_are_named_once_each(condition: str, asked: list[str | None]):
    assert KNOWN.other_finished_statuses(condition, asked) == OTHERS


@pytest.mark.parametrize(
    "condition",
    [
        "",
        "status != Done",
        "NOT (status = Done)",
        "statusCategory = Done",
        "statusCategory != Done",
        'status = "To Do"',
        "status = Odd",
        'status in (Done, Closed, "Won\'t do")',
        'labels = "status = Done"',
        "resolution = Done",
        "status = Done OR statusCategory = Done",
        "project = ENG AND (statusCategory = Done OR status in (Done, Closed))",
        "NOT (status != Done AND status != Closed AND statusCategory != Done)",
    ],
)
def test_nothing_is_named_when_nothing_is_missing(condition: str):
    assert KNOWN.other_finished_statuses(condition, []) is None


def test_a_change_to_one_of_them_is_named_also_when_the_condition_covers_all():
    assert KNOWN.other_finished_statuses("statusCategory = Done", ["Done"]) == OTHERS


def test_two_of_three_finished_statuses_still_leave_one_out():
    assert "covers only Closed and Done. Other finished statuses in Jira: Won't do." in (
        KNOWN.other_finished_statuses("status in (Done, Closed)", [])
    )


def test_nothing_is_named_on_a_jira_with_one_finished_status():
    one = JiraKnownValues(issue_types={}, versions=[], statuses=[T.TO_DO, T.DONE, T.SECOND_DONE])

    assert one.other_finished_statuses("status = Done", ["Done"]) is None


def test_at_most_ten_are_named():
    many = [JiraStatus(id=f"{number}", name=f"End {number:02}", category="done") for number in range(100, 112)]
    note = JiraKnownValues(issue_types={}, versions=[], statuses=[T.DONE, *many]).other_finished_statuses(
        "status = Done", []
    )

    assert "End 109 and 2 more. For all" in note


def test_the_values_jira_lists():
    assert KNOWN.names(JiraFieldName.TYPE) == ["Bug", "Task", "Incident"]
    assert KNOWN.names(JiraFieldName.FIX_VERSION) == ["1.0"]
    assert KNOWN.names(JiraFieldName.OPEN_OR_DONE) == ["open", "done"]
    assert KNOWN.names(JiraFieldName.PRIORITY) == []


def test_no_list_can_be_forgotten():
    with pytest.raises(ValidationError, match="3 validation errors"):
        JiraKnownValues()
