"""What the calls of a run come to together."""

import pytest
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes

R = RefusalReason


@pytest.mark.parametrize(
    ("reasons", "decides"),
    [
        ([R.INVALID_QUERY, R.UNKNOWN_VALUE], R.UNKNOWN_VALUE),
        ([R.UNKNOWN_VALUE, R.NO_MATCHES], R.NO_MATCHES),
        ([R.NO_MATCHES, R.TOO_MANY_RESULTS], R.TOO_MANY_RESULTS),
        ([R.TOO_MANY_RESULTS, R.INVALID_CONFIGURATION], R.INVALID_CONFIGURATION),
        ([R.INVALID_CONFIGURATION, R.ACCESS_DENIED], R.ACCESS_DENIED),
        ([R.ACCESS_DENIED, R.SOURCE_ANSWER_MALFORMED], R.SOURCE_ANSWER_MALFORMED),
        ([R.SOURCE_ANSWER_MALFORMED, R.SOURCE_UNAVAILABLE], R.SOURCE_UNAVAILABLE),
    ],
)
def test_the_first_reason_of_the_list_decides(reasons: list[RefusalReason], decides: RefusalReason):
    failed = [JiraCallRecord(failure=reason) for reason in reasons]

    assert JiraToolOutcomes(records=failed).failure.failure is decides
    assert JiraToolOutcomes(records=[*failed, JiraCallRecord(found=True)]).failure is None


@pytest.mark.parametrize("newest_first", [False, True])
def test_of_calls_with_one_reason_the_sentence_the_user_must_read_decides(newest_first: bool):
    own = JiraCallRecord(failure=R.INVALID_QUERY)
    named = JiraCallRecord(failure=R.INVALID_QUERY, sentence="Give me your name.")
    of_jira = JiraCallRecord(failure=R.INVALID_QUERY, sentence="I could not write a query.", always_said=True)
    step = -1 if newest_first else 1

    assert JiraToolOutcomes(records=[own, named][::step]).failure is named
    assert JiraToolOutcomes(records=[own, named, of_jira][::step]).failure is of_jira


def _outcomes(*calls: list[tuple[str, str, str]]) -> JiraToolOutcomes:
    parts = [[JiraShownPart(key=key, part=part, shown=shown) for key, part, shown in call] for call in calls]
    return JiraToolOutcomes(records=[JiraCallRecord(found=True, parts=call) for call in parts])


def test_what_was_left_out_is_told_until_a_later_call_shows_it():
    first = [("ENG-10", "comments", "nothing"), ("ENG-9", "comments", "nothing"), ("ENG-2", "history", "some")]

    outcomes = _outcomes(first)
    assert (outcomes.not_read, outcomes.not_shown_in_full) == (["ENG-9", "ENG-10"], ["ENG-2"])

    outcomes = _outcomes(first, [("ENG-10", "comments", "all"), ("ENG-9", "comments", "some")])
    assert (outcomes.not_read, outcomes.not_shown_in_full) == ([], ["ENG-2", "ENG-9"])


def test_a_ticket_of_which_another_part_was_shown_is_not_called_unread():
    outcomes = _outcomes([("ENG-1", "comments", "nothing"), ("ENG-1", "related", "all")])

    assert (outcomes.not_read, outcomes.not_shown_in_full) == ([], ["ENG-1"])
