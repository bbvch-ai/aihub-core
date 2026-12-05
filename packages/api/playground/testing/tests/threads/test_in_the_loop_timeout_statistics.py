"""A request settled by its timeout, or a delegation answered by a failure, is no longer open, and a timeout shows."""

from typing import Any

from swiss_ai_hub.api.routes.thread.dto.statistics.intermediate_display_stats import IntermediateDisplayStats


def _stats(*runs: dict[str, Any]) -> IntermediateDisplayStats:
    stats = IntermediateDisplayStats(display_id="display")
    for run in runs:
        stats.update_from_run_data(run)
    return stats


def test_a_timed_out_question_is_settled_and_reported():
    stats = _stats(
        {
            "hitl_request_events": 1,
            "hitl_timeout_events": 1,
            "hitl_request_ids": ["q1"],
            "hitl_settled_request_ids": ["q1"],
        }
    )

    assert not stats.open_hitl
    assert stats.has_timeouts


def test_an_unanswered_question_without_timeout_stays_open():
    stats = _stats(
        {
            "hitl_request_events": 2,
            "hitl_response_events": 1,
            "hitl_request_ids": ["q1", "q2"],
            "hitl_settled_request_ids": ["q1"],
        }
    )

    assert stats.open_hitl
    assert not stats.has_timeouts


def test_delegations_answered_by_a_response_a_failure_or_a_timeout_are_all_settled():
    stats = _stats(
        {
            "aitl_request_events": 3,
            "aitl_response_events": 2,
            "aitl_timeout_events": 1,
            "aitl_request_ids": ["d1", "d2", "d3"],
            "aitl_settled_request_ids": ["d1", "d2", "d3"],
        }
    )

    assert not stats.open_aitl


def test_a_late_answer_to_a_timed_out_delegation_does_not_hide_one_still_open():
    stats = _stats(
        {
            "aitl_request_events": 2,
            "aitl_response_events": 1,
            "aitl_timeout_events": 1,
            "aitl_request_ids": ["d1", "d2"],
            "aitl_settled_request_ids": ["d1"],
        }
    )

    assert stats.open_aitl


def test_a_request_settled_in_another_run_of_the_display_is_not_open():
    stats = _stats(
        {"bitl_request_events": 1, "bitl_request_ids": ["b1"]},
        {"bitl_response_events": 1, "bitl_settled_request_ids": ["b1"]},
    )

    assert not stats.open_bitl
