"""Which side of the tickets a profile's fixed filter leaves, read without Jira. In doubt neither."""

import pytest
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

IN_REVIEW = JiraStatus(id="8", name="In Review", category="indeterminate", category_name="In Progress")
STATUSES = [*T.STATUSES, IN_REVIEW]


@pytest.mark.parametrize(
    ("condition", "side"),
    [
        ("statusCategory = Done", "finished"),
        ("statusCategory = done AND type = Bug", "finished"),
        ("NOT statusCategory != Done", "finished"),
        ("NOT (statusCategory != Done OR type = Epic)", "finished"),
        ('statusCategory not in ("To Do", "In Progress", "No Category")', "finished"),
        ("status = Done", "finished"),
        ("status = 3", "finished"),
        ('status in (Done, "Won\'t do")', "finished"),
        ("(status = Done AND type = Bug) OR (statusCategory = Done AND labels = web)", "finished"),
        ("statusCategory in (Done, 'To Do') AND status = Closed", "finished"),
        ("status = Done AND resolution is EMPTY", "finished"),
        ("statusCategory != Done", "open"),
        ('status in ("To Do", Odd)', "open"),
        ('statusCategory in ("To Do", "In Progress")', "open"),
        ('status = "In Review"', "open"),
        ("resolution is EMPTY", "unresolved"),
        ("resolution = EMPTY", "unresolved"),
        ("resolution = Unresolved", "unresolved"),
        ("resolution in (Unresolved)", "unresolved"),
        ("NOT resolution is not EMPTY", "unresolved"),
        ("resolved is EMPTY AND project = ENG", "unresolved"),
        ("resolution is not EMPTY", "resolved"),
        ("NOT resolution is EMPTY", "resolved"),
        ("NOT (resolution = Unresolved)", "resolved"),
        ("resolution != Unresolved", "resolved"),
        ("resolution = Fixed", "resolved"),
        ("resolution in (Fixed, Duplicate)", "resolved"),
        ("resolved >= -30d", "resolved"),
        ('resolutiondate < "2026-01-01"', "resolved"),
        ("resolved >= startOfMonth()", "resolved"),
        ("resolved is not EMPTY", "resolved"),
        ("resolution = Fixed OR resolved >= -30d", "resolved"),
        ("", None),
        ("type = Bug", None),
        ("status = Done OR type = Bug", None),
        ("NOT (status = Done AND type = Bug)", None),
        ('status in ("In Review", Done)', None),
        ("status != Done", None),
        ("status = Odd", None),
        ("status in (Done, Odd)", None),
        ("status = Done OR statusCategory != Done", None),
        ("status in (Done, Unheard)", None),
        ("status was Done", None),
        ("status changed to Done", None),
        ("resolution != Fixed", None),
        ("NOT resolution = Fixed", None),
        ("resolution in (Unresolved, Fixed)", None),
        ("resolution was Fixed", None),
        ("NOT resolved >= -30d", None),
        ("resolution is EMPTY OR resolution = Fixed", None),
        ("status = Done OR resolution = Fixed", None),
        ("resolution is EMPTY OR type = Bug", None),
    ],
)
def test_the_side_a_filter_leaves(condition: str, side: str | None):
    assert JiraProfileFilter.of(condition, STATUSES).side == side


@pytest.mark.parametrize(
    ("condition", "status"),
    [
        ("status = Done", "Done"),
        ("status = 3", "Done"),
        ('statusCategory = Done AND status not in (Closed, "Won\'t do")', "Done"),
        ("status in (Done, Closed)", None),
        ("statusCategory = Done", None),
        ("resolution = Fixed", None),
        ("status = Odd", None),
    ],
)
def test_the_only_status_a_filter_leaves(condition: str, status: str | None):
    """Two statuses of the name Done are one to a user."""
    assert JiraProfileFilter.of(condition, STATUSES).only_status == status


@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
def test_each_side_has_its_note_in_every_language(locale: str):
    filters = ["status = Done", 'status = "To Do"', "resolution = Fixed", "resolution is EMPTY"]

    notes = {JiraProfileFilter.of(text, STATUSES).note(LocaleHandler(locale)) for text in filters}

    assert len(notes) == 4
    assert not any("jira_agent" in note for note in notes)
    assert JiraProfileFilter.of("type = Bug", STATUSES).note(LocaleHandler(locale)) is None
