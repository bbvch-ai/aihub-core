"""Everything a reader must know before the number, the same for a list and a count."""

import pytest

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_head import JiraSelectionHead
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(issue_types={}, versions=[], statuses=T.STATUSES)
ONLY_DONE = KNOWN.other_finished_statuses("status = Done", [])


def _head(
    condition: str = "",
    profile_filter: str = "",
    request: JiraCountRequest | None = None,
    change: JiraChangeFilter | None = None,
    terms: tuple[str, ...] = (),
    place: JiraTermPlace = JiraTermPlace.COMMENTS,
) -> list[str]:
    return JiraSelectionHead.lines(
        condition, JiraProfileFilter.of(profile_filter, T.STATUSES), request, change, terms, place, KNOWN
    )


def test_nothing_to_say():
    assert _head("project = ENG") == []
    assert _head(terms=("mypy",), place=JiraTermPlace.TITLE) == []


def test_other_finished_statuses_are_named_wherever_one_is_asked_for():
    assert ONLY_DONE
    assert _head("status = Done") == [ONLY_DONE]
    assert _head(request=JiraCountRequest.from_arguments(share_of="status=Done")) == [ONLY_DONE]
    assert _head(change=JiraChangeFilter.from_arguments("status=Done"))[1:] == [ONLY_DONE]


@pytest.mark.parametrize("profile_filter", ["statusCategory = Done", "statusCategory != Done", "resolution = Fixed"])
def test_no_advice_that_a_profile_with_one_side_refuses(profile_filter: str):
    [line] = _head("status = Done", profile_filter)

    assert ONLY_DONE == f"{line} For all of them, ask for finished tickets (open_or_done=done)."


def test_the_change_comes_first_then_the_words_in_comments():
    change = JiraChangeFilter.from_arguments("closed")

    assert _head("status = Done", change=change, terms=("mypy",)) == [
        change.description("status = Done", KNOWN.statuses),
        JiraTermMatch.comment_note(["mypy"]),
        ONLY_DONE,
    ]


@pytest.mark.parametrize(
    ("profile_filter", "hidden"),
    [
        ("statusCategory = Done", "tickets that are open today, such as those closed and opened again,"),
        (
            "status in (Done, Closed) AND type = Bug",
            "tickets that are open today, such as those closed and opened again,",
        ),
        ("statusCategory != Done", "tickets that are done today"),
        ("resolution is EMPTY", "tickets that are resolved today"),
        ("resolution = Fixed", "tickets that are unresolved today"),
        ("status != Done", "other tickets with such a change"),
        ("status was Done", "other tickets with such a change"),
    ],
)
def test_a_change_beside_a_profile_that_selects_by_todays_status(profile_filter: str, hidden: str):
    change = JiraChangeFilter.from_arguments("closed")

    assert _head(profile_filter=profile_filter, change=change)[1:] == [
        f"This profile only sees tickets that match its fixed filter today, so {hidden} can be missing."
    ]
    assert _head(profile_filter=profile_filter) == []
    assert _head(profile_filter="type = Bug", change=change)[1:] == []
