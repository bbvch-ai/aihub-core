"""An asked agent's progress pushes its caller's deadline back, up to the request's maximum, all up the chain."""

import inspect
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentDelegationDeadline,
    AgentInTheLoop,
    AgentInTheLoopTimeoutEvent,
    StartEvent,
)
from swiss_ai_hub.core.topic_managers import AgentClassTopicManager, AgentThreadTopicManager
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.dispatchers import in_the_loop_deadlines
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.dispatchers.in_the_loop_deadlines import InTheLoopDeadlines

THREAD = AgentThreadTopicManager(
    agent_class="LoopAgent", agent_id="loop", thread_id="thread", display_id="display", run_id="run"
)


class _RunContext:
    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.values = values or {}
        self.reads = 0

    async def get(self, key: str, default: Any = None) -> Any:
        self.reads += 1
        return self.values.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = value


class _JetStream:
    def __init__(self, reachable: bool = True) -> None:
        self.published: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.reachable = reachable

    async def publish(self, subject: str, payload: bytes, headers: dict[str, str]) -> None:
        if not self.reachable:
            raise TimeoutError("nats: timeout")
        self.published.append((subject, json.loads(payload), headers))


def _deadlines(js: _JetStream) -> InTheLoopDeadlines:
    return InTheLoopDeadlines(js, AgentClassTopicManager(agent_class="LoopAgent"))


def _caller(run_id: str) -> AgentInstanceTopic:
    return AgentInstanceTopic(
        agent_class="LoopAgent",
        agent_id="loop",
        thread_id="thread",
        display_id="display",
        run_id=run_id,
        event_type="control_event",
        event_name="StartEvent",
        event_id="event",
    )


def _delegation(
    deadline: AgentDelegationDeadline | None, request_event_id: str = "request", caller_run: str = "run"
) -> AgentDelegation:
    return AgentDelegation(
        caller=_caller(caller_run),
        request_event_id=request_event_id,
        depth=1,
        response_event_names=["AgentInTheLoopResponseEvent"],
        exception_event_names=["AgentInTheLoopExceptionEvent"],
        deadline=deadline,
    )


def _request(timeout_seconds: float = 180, max_timeout_seconds: float | None = 600):
    return AgentInTheLoop.invoke(
        agent_class="RAGAgent",
        agent_id="rag",
        start_event=StartEvent(),
        timeout_seconds=timeout_seconds,
        max_timeout_seconds=max_timeout_seconds,
    )


def _fires_in(headers: dict[str, str]) -> float:
    fires_at = datetime.strptime(headers["Nats-Schedule"], "@at %Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return (fires_at - datetime.now(UTC)).total_seconds()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    now = SimpleNamespace(seconds=0.0)
    monkeypatch.setattr(in_the_loop_deadlines, "time", SimpleNamespace(monotonic=lambda: now.seconds))
    return now


@pytest.mark.asyncio
async def test_a_request_without_a_maximum_keeps_its_fixed_deadline(clock):
    js = _JetStream()
    deadlines = _deadlines(js)

    deadline = await deadlines.arm(_request(max_timeout_seconds=None), THREAD, _RunContext())
    await deadlines.extend(_delegation(deadline))

    assert deadline is None
    assert len(js.published) == 1


@pytest.mark.asyncio
async def test_progress_replaces_the_pending_timeout_with_a_later_one(clock):
    js = _JetStream()
    deadlines = _deadlines(js)
    deadline = await deadlines.arm(_request(), THREAD, _RunContext())
    deadline.timeout_seconds = 300

    await deadlines.extend(_delegation(deadline))

    [(armed_on, armed, armed_headers), (moved_on, moved, moved_headers)] = js.published
    assert moved_on == armed_on, "only a message on the same subject replaces the pending schedule"
    assert moved_headers["Nats-Schedule-Target"] == armed_headers["Nats-Schedule-Target"]
    assert (moved["event_id"], moved["request_event_id"]) == (armed["event_id"], armed["request_event_id"])
    assert _fires_in(moved_headers) == pytest.approx(300, abs=3)
    assert moved["max_timeout_seconds"] is None


@pytest.mark.asyncio
async def test_no_progress_moves_the_deadline_past_the_maximum(clock):
    js = _JetStream()
    deadlines = _deadlines(js)
    deadline = await deadlines.arm(_request(), THREAD, _RunContext())
    deadline.latest_at = datetime.now(UTC) + timedelta(seconds=60)

    await deadlines.extend(_delegation(deadline))

    _, timeout, headers = js.published[-1]
    assert _fires_in(headers) == pytest.approx(60, abs=3)
    assert timeout["max_timeout_seconds"] == 600, "the caller tells a maximum reached from an agent gone silent"

    clock.seconds = 1000
    deadline.latest_at = datetime.now(UTC) - timedelta(seconds=1)
    await deadlines.extend(_delegation(deadline))
    assert len(js.published) == 2


@pytest.mark.asyncio
async def test_a_stream_of_progress_moves_the_deadline_once_per_interval(clock):
    js = _JetStream()
    deadlines = _deadlines(js)
    delegation = _delegation(await deadlines.arm(_request(), THREAD, _RunContext()))

    for clock.seconds in (0, 1, 5, 9.9):
        await deadlines.extend(delegation)
    assert len(js.published) == 2

    clock.seconds = 10
    await deadlines.extend(delegation)
    assert len(js.published) == 3


@pytest.mark.asyncio
async def test_a_deadline_that_cannot_be_moved_does_not_fail_the_work(clock):
    js = _JetStream()
    deadlines = _deadlines(js)
    delegation = _delegation(await deadlines.arm(_request(), THREAD, _RunContext()))
    js.reachable = False

    await deadlines.extend(delegation)

    assert len(js.published) == 1


@pytest.mark.asyncio
async def test_progress_keeps_every_run_up_the_chain_waiting(monkeypatch: pytest.MonkeyPatch, clock):
    deadline = await _deadlines(_JetStream()).arm(_request(), THREAD, _RunContext())
    extended = []

    async def extend(delegation: AgentDelegation) -> None:
        extended.append(delegation.request_event_id)

    middle = _RunContext(
        {"delegated_by": _delegation(deadline, "first asks second", caller_run="first").model_dump(mode="json")}
    )
    contexts = {"second": middle, "first": _RunContext()}
    monkeypatch.setattr(RunContext, "for_topic", lambda redis, topic: contexts[topic.run_id])
    dispatcher = SimpleNamespace(
        _DELEGATED_BY_KEY="delegated_by", redis=None, in_the_loop_deadlines=SimpleNamespace(extend=extend)
    )
    third = _RunContext(
        {"delegated_by": _delegation(deadline, "second asks third", caller_run="second").model_dump(mode="json")}
    )

    waiting = await AgentDispatcher._delegations_waiting_on(dispatcher, third)
    await AgentDispatcher._report_progress(dispatcher, waiting)

    assert extended == ["second asks third", "first asks second"]


@pytest.mark.asyncio
async def test_everything_a_run_shows_is_progress():
    shown, reported = [], []

    async def publish_event(event, subject) -> None:
        shown.append(event)

    async def on_displayed() -> None:
        reported.append(len(shown))

    displayer = EventDisplayer(SimpleNamespace(publish_event=publish_event), THREAD, on_displayed=on_displayed)

    await displayer.display_thought("3 of 130: invoice.pdf")
    await displayer.display_chunk("The", model_name="model")

    assert reported == [1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize("delegated", [True, False])
async def test_a_steps_displayer_moves_the_deadline_without_a_read_per_token(
    monkeypatch: pytest.MonkeyPatch, clock, delegated: bool
):
    js = _JetStream()
    deadlines = _deadlines(js)
    deadline = await deadlines.arm(_request(), THREAD, _RunContext())
    monkeypatch.setattr(RunContext, "for_topic", lambda redis, topic: _RunContext())
    run_context = _RunContext({"delegated_by": _delegation(deadline).model_dump(mode="json")} if delegated else None)

    async def publish_event(event, subject) -> None:
        pass

    dispatcher = object.__new__(AgentDispatcher)
    dispatcher.redis = None
    dispatcher.js_publisher = SimpleNamespace(publish_event=publish_event)
    dispatcher.in_the_loop_deadlines = deadlines
    monkeypatch.setattr(dispatcher, "get_topic_manager_for_thread", lambda topic: THREAD, raising=False)
    parameter = inspect.Parameter("displayer", inspect.Parameter.KEYWORD_ONLY, annotation=EventDisplayer)

    displayer = await dispatcher._get_parameter_value(
        parameter, {}, SimpleNamespace(), run_context, SimpleNamespace(), _caller("run")
    )
    for _ in range(50):
        await displayer.display_chunk("token", model_name="model")

    assert run_context.reads == 1
    assert len(js.published) == (2 if delegated else 1)


@pytest.mark.asyncio
@pytest.mark.parametrize(("max_timeout_seconds", "waited"), [(None, "180 s"), (600, "600 s")])
async def test_the_stopped_agent_is_told_how_long_its_caller_waited(max_timeout_seconds: float | None, waited: str):
    published = []

    async def callee_of(timeout, run_context) -> AgentInstanceTopic:
        return _caller("callee")

    async def publish_on(event, topic_manager) -> None:
        published.append(event)

    dispatcher = SimpleNamespace(in_the_loop_deadlines=SimpleNamespace(callee_of=callee_of), _publish_on=publish_on)
    timeout = AgentInTheLoopTimeoutEvent(
        request_event_id="request", timeout_seconds=180, max_timeout_seconds=max_timeout_seconds
    )

    await AgentDispatcher._stop_timed_out_callee(dispatcher, timeout, _RunContext(), _caller("run"))

    assert published[0].message == f"LoopAgent/loop stopped waiting after {waited}"
