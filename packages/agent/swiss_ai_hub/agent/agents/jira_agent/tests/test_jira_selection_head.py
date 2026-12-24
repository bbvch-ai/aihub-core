"""Everything a reader must know before the number, the same for a list and a count."""

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_head import JiraSelectionHead
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(issue_types={}, versions=[], statuses=T.STATUSES)
ONLY_DONE = KNOWN.other_finished_statuses("status = Done", [])


def _head(
    condition: str = "",
    request: JiraCountRequest | None = None,
    change: JiraChangeFilter | None = None,
    terms: tuple[str, ...] = (),
    place: JiraTermPlace = JiraTermPlace.COMMENTS,
) -> list[str]:
    return JiraSelectionHead.lines(condition, request, change, terms, place, KNOWN)


def test_nothing_to_say():
    assert _head("project = ENG") == []
    assert _head(terms=("mypy",), place=JiraTermPlace.TITLE) == []


def test_other_finished_statuses_are_named_wherever_one_is_asked_for():
    assert ONLY_DONE
    assert _head("status = Done") == [ONLY_DONE]
    assert _head(request=JiraCountRequest.from_arguments(share_of="status=Done")) == [ONLY_DONE]
    assert _head(change=JiraChangeFilter.from_arguments("status=Done"))[1:] == [ONLY_DONE]


def test_the_change_comes_first_then_the_words_in_comments():
    change = JiraChangeFilter.from_arguments("closed")

    assert _head("status = Done", change=change, terms=("mypy",)) == [
        change.description("status = Done", KNOWN.statuses),
        JiraTermMatch.comment_note(["mypy"]),
        ONLY_DONE,
    ]
