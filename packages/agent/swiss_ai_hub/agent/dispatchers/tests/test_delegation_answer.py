"""A delegated run answers the run that delegated it when it ends, from its own dispatcher, through JetStream."""

from types import SimpleNamespace
from typing import Any

import pytest
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopResponseEvent,
    ExceptionEvent,
    StopEvent,
)
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher

CALLER = AgentInstanceTopic(
    agent_class="UniversalAgent",
    agent_id="assistant",
    thread_id="caller-thread",
    display_id="caller-display",
    run_id="caller-run",
    event_type="control_event",
    event_name="StartEvent",
    event_id="event",
)


class _RunContext:
    def __init__(self, values: dict[str, Any]) -> None:
        self.values = values

    async def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


def _dispatcher() -> SimpleNamespace:
    published = []

    async def publish_on(event, topic_manager) -> None:
        published.append((event, topic_manager))

    return SimpleNamespace(_DELEGATED_BY_KEY="delegated_by", _publish_on=publish_on, published=published)


class DelegationAnswerTestResponseEvent(AgentInTheLoopResponseEvent):
    """A caller's own response class, as a custom `AgentInTheLoop` helper declares it."""


def _delegated(
    response: list[str] | None = None,
    exception: list[str] | None = None,
) -> _RunContext:
    delegation = AgentDelegation(
        caller=CALLER,
        request_event_id="request",
        depth=1,
        response_event_names=response or AgentInTheLoopResponseEvent.parent_event_names_from_class(),
        exception_event_names=exception or AgentInTheLoopExceptionEvent.parent_event_names_from_class(),
    )
    return _RunContext({"delegated_by": delegation.model_dump(mode="json")})


@pytest.mark.asyncio
async def test_a_stop_answers_the_caller_s_run():
    dispatcher = _dispatcher()

    await AgentDispatcher._answer_delegating_run(dispatcher, StopEvent(), _delegated())

    [(answer, topic_manager)] = dispatcher.published
    assert answer.is_aitl_response_event
    assert answer.request_event_id == "request"
    assert topic_manager.get_subject_for_control_event_in_thread(answer.event_name, answer.event_id).startswith(
        "agent.UniversalAgent.assistant.caller-thread.caller-display.caller-run.control_event."
    )


@pytest.mark.asyncio
async def test_a_failure_answers_the_caller_s_run_as_an_exception():
    dispatcher = _dispatcher()

    await AgentDispatcher._answer_delegating_run(dispatcher, ExceptionEvent(message="boom"), _delegated())

    [(answer, _)] = dispatcher.published
    assert answer.is_aitl_exception_event
    assert answer.exception_event.message == "boom"


@pytest.mark.asyncio
async def test_a_run_nobody_delegated_answers_nobody():
    dispatcher = _dispatcher()

    await AgentDispatcher._answer_delegating_run(dispatcher, StopEvent(), _RunContext({}))

    assert dispatcher.published == []


@pytest.mark.asyncio
async def test_the_answer_carries_the_caller_s_own_response_class():
    """The caller's steps match answers by exact class, so a base response would never reach a custom one's step."""
    dispatcher = _dispatcher()
    names = DelegationAnswerTestResponseEvent.parent_event_names_from_class()

    await AgentDispatcher._answer_delegating_run(dispatcher, StopEvent(), _delegated(response=names))

    [(answer, _)] = dispatcher.published
    assert type(answer) is DelegationAnswerTestResponseEvent
    assert answer.request_event_id == "request"


@pytest.mark.asyncio
async def test_a_class_the_delegate_does_not_know_keeps_its_name_for_the_caller():
    """The delegate rarely imports the caller's classes; the answer must still reach the caller under their names."""
    dispatcher = _dispatcher()
    names = ["CallerOnlyExceptionEvent", *AgentInTheLoopExceptionEvent.parent_event_names_from_class()]

    await AgentDispatcher._answer_delegating_run(
        dispatcher, ExceptionEvent(message="boom"), _delegated(exception=names)
    )

    [(answer, _)] = dispatcher.published
    assert answer.event_name == "CallerOnlyExceptionEvent"
    assert answer.is_aitl_exception_event
    sent = BaseEvent.deserialize_event(answer.model_dump_json(serialize_as_any=True))
    assert sent.event_name == "CallerOnlyExceptionEvent"
    assert sent._parent_event_names == names
    assert sent.request_event_id == "request"
