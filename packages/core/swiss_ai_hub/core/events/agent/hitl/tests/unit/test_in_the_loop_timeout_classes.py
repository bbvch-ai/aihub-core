"""Steps match their inputs by exact class, so each kind of question, and each custom helper, times out as its own
class, as it is answered as its own class."""

import pytest

from swiss_ai_hub.core.events.agent import (
    AgentInTheLoop,
    AgentInTheLoopTimeoutEvent,
    HumanInTheLoop,
    HumanInTheLoopChatTimeoutEvent,
    HumanInTheLoopConfirmationRequestEvent,
    HumanInTheLoopConfirmationTimeoutEvent,
    HumanInTheLoopInput,
    HumanInTheLoopInputTimeoutEvent,
    HumanInTheLoopTimeoutEvent,
    StartEvent,
)


class TimeoutClassTestInputTimeoutEvent(HumanInTheLoopInputTimeoutEvent):
    """A custom question's own timeout."""


class TimeoutClassTestInput(HumanInTheLoopInput):
    timeout = TimeoutClassTestInputTimeoutEvent


class TimeoutClassTestDelegationTimeoutEvent(AgentInTheLoopTimeoutEvent):
    """A custom delegation's own timeout."""


class TimeoutClassTestDelegation(AgentInTheLoop):
    timeout = TimeoutClassTestDelegationTimeoutEvent


@pytest.mark.parametrize(
    ("helper", "timeout_class"),
    [
        (HumanInTheLoop.input, HumanInTheLoopInputTimeoutEvent),
        (HumanInTheLoop.confirmation, HumanInTheLoopConfirmationTimeoutEvent),
        (HumanInTheLoop.chat, HumanInTheLoopChatTimeoutEvent),
    ],
)
def test_each_kind_of_question_times_out_as_its_helper_declares(helper, timeout_class):
    request = helper.invoke("Go?", timeout_seconds=5)

    timeout = request.timed_out()

    assert helper.timeout is timeout_class
    assert type(timeout) is timeout_class
    assert timeout.request_event_id == request.event_id


def test_the_kinds_are_distinct_classes():
    """One shared class would wake a confirmation's fallback step when an input question times out."""
    assert len({HumanInTheLoop.input.timeout, HumanInTheLoop.confirmation.timeout, HumanInTheLoop.chat.timeout}) == 3


def test_a_custom_question_times_out_as_its_own_class():
    assert (
        type(TimeoutClassTestInput.invoke("Name?", timeout_seconds=5).timed_out()) is TimeoutClassTestInputTimeoutEvent
    )


def test_a_custom_delegation_times_out_as_its_own_class():
    request = TimeoutClassTestDelegation.invoke(
        agent_class="RAGAgent", agent_id="rag", start_event=StartEvent(), timeout_seconds=5
    )

    assert type(request.timed_out()) is TimeoutClassTestDelegationTimeoutEvent


def test_a_request_built_without_a_helper_times_out_as_its_kind():
    """A tool approval is a confirmation request built directly, and is read back without the helper's class."""
    request = HumanInTheLoopConfirmationRequestEvent(
        question="Run it?", timeout_seconds=5, topic=HumanInTheLoop.confirmation.invoke("Go?").topic
    )

    assert type(request.timed_out()) is HumanInTheLoopConfirmationTimeoutEvent
    assert isinstance(request.timed_out(), HumanInTheLoopTimeoutEvent)
