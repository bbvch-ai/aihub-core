"""An agent a run gave up on is stopped: once the request's deadline passes, the delegated run ends and its late result
is never acted on, so it does no work nobody waits for."""

import asyncio
from typing import Any, ClassVar

import pytest
from swiss_ai_hub.core.events.agent import AgentInTheLoop, StopEvent, UserMessageEvent
from swiss_ai_hub.core.i18n import LocaleString

from playground.minimal_workflow.agent_in_the_loop_workflow.tests.test_tool_call_delegation import _config, _message
from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner
from swiss_ai_hub.agent.workflow.decorators.step import step

DEADLINE_SECONDS = 3
WORKER_SECONDS = 8


class LingeringWorker(Agent):
    name: ClassVar[LocaleString] = LocaleString(en="Lingering Worker")
    description: ClassVar[LocaleString] = LocaleString(en="Answers long after it was asked")
    finished: ClassVar[asyncio.Event | None] = None

    @step()
    async def slow_step(self, event: UserMessageEvent) -> StopEvent:
        await asyncio.sleep(WORKER_SECONDS)
        LingeringWorker.finished.set()
        return StopEvent(result=42)


class GivingUpCaller(Agent):
    name: ClassVar[LocaleString] = LocaleString(en="Giving-up Caller")
    description: ClassVar[LocaleString] = LocaleString(en="Waits a few seconds for its worker")

    @step()
    async def delegate_step(self, event: UserMessageEvent) -> AgentInTheLoop.request:
        return AgentInTheLoop.invoke(
            agent_class="LingeringWorker",
            agent_id="lingering_worker",
            start_event=event,
            share_thread_id=False,
            share_display_id=False,
            timeout_seconds=DEADLINE_SECONDS,
        )

    @step()
    async def timed_out_step(self, timeout: AgentInTheLoop.timeout) -> StopEvent:
        return StopEvent()


@pytest.fixture
def handled_results(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    original = AgentDispatcher._handle_step_result_event

    async def spy(self: AgentDispatcher, event: Any, topic: Any) -> None:
        seen.append((topic.agent_class, event.event_name))
        await original(self, event, topic)

    monkeypatch.setattr(AgentDispatcher, "_handle_step_result_event", spy)
    return seen


@pytest.mark.asyncio
async def test_a_delegated_run_is_stopped_when_its_caller_stops_waiting(handled_results: list[tuple[str, str]]) -> None:
    LingeringWorker.finished = asyncio.Event()
    worker = AgentTestRunner(agent_type=LingeringWorker, agent_config=_config(LingeringWorker, "lingering_worker"))
    caller = AgentTestRunner(agent_type=GivingUpCaller, agent_config=_config(GivingUpCaller, "giving_up_caller"))
    async with worker.test_run(), caller.test_run() as topic:
        await caller.send_event_from_topic(start_event=_message("21"), topic=topic)
        await caller.wait_for_event(AgentInTheLoop.timeout, timeout=20)
        await caller.wait_for_event(StopEvent, timeout=10)
        callee = caller.get_event_of_class(AgentInTheLoop.request).other_agent_topic
        await asyncio.wait_for(LingeringWorker.finished.wait(), timeout=WORKER_SECONDS + 5)
        await asyncio.sleep(1)

        assert await worker.dispatcher.step_store.is_execution_context_crashed(callee.execution_context_id)
        assert ("LingeringWorker", "StopEvent") not in handled_results
        with pytest.raises(TimeoutError):
            await caller.wait_for_event(AgentInTheLoop.response, timeout=2)
