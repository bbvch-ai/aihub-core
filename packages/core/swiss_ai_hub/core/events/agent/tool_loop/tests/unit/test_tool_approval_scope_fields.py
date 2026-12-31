"""An approval remembers nothing unless the user chose so; a request from an agent that offers no choices, and an answer
from a client that knows none, keep meaning a plain yes/no for this call."""

from swiss_ai_hub.core.events.agent import (
    ToolApprovalChoice,
    ToolApprovalRequestEvent,
    ToolApprovalResponseEvent,
    ToolEvent,
)
from swiss_ai_hub.core.topics import PartialAgentTopic


def _request(**fields) -> ToolApprovalRequestEvent:
    return ToolApprovalRequestEvent(
        question="Allow Run Command?",
        topic=PartialAgentTopic(event_type="control_event", event_name="ToolApprovalResponseEvent"),
        tool_call_id="call-1",
        name="run_command",
        kind="function",
        **fields,
    )


def test_a_request_offers_no_choices_and_no_purpose_by_default() -> None:
    request = _request()

    assert request.choices == []
    assert request.covers is None
    assert request.purpose is None


def test_an_answer_without_remember_approves_this_call_only() -> None:
    answer = ToolApprovalResponseEvent.model_validate(
        {"response": True, "request_event": _request().model_dump(mode="json")}
    )

    assert answer.remember is False


def test_choices_survive_the_round_trip_through_json() -> None:
    choices = [
        ToolApprovalChoice(label="Allow only this call", remember=False),
        ToolApprovalChoice(label="Allow for the rest of this conversation", remember=True),
    ]
    covers = "Allowing the rest of this conversation also allows: Write File"
    request = _request(choices=choices, purpose="The assistant's own description (not checked): Sum Q3", covers=covers)

    restored = ToolApprovalRequestEvent.model_validate(request.model_dump(mode="json"))

    assert restored.choices == choices
    assert restored.purpose == request.purpose
    assert restored.covers == covers


def test_a_tool_event_carries_no_purpose_by_default() -> None:
    assert ToolEvent(name="run_command").purpose is None
