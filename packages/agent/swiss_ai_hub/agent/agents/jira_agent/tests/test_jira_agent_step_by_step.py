"""A turn with tool loop mode on the real dispatcher, next to a profile saved before the mode existed.

Needs the dev stack (NATS + Valkey) but neither Jira nor a model. Marked self_hosted so the lean CI skips it.
"""

import asyncio
import socket
from typing import Any
from urllib.parse import urlsplit

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.events.agent import (
    LLMStopEvent,
    RefusalReason,
    RefusalStopEvent,
    RunToolLoopEvent,
    StopEvent,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.testing import async_test
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topic_managers import AgentTopicManager

from swiss_ai_hub.agent.agents.jira_agent import JiraAgent
from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner

pytestmark = pytest.mark.self_hosted
_CONVERSATION = "swiss_ai_hub.agent.capabilities.conversation.conversation"


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch) -> JiraToolBench:
    async def nothing(*_: Any, **__: Any) -> None:
        return None

    monkeypatch.setattr(f"{_CONVERSATION}.generate_title", nothing)
    monkeypatch.setattr(f"{_CONVERSATION}.generate_follow_up_questions", nothing)
    monkeypatch.setattr(AccessChecker, "from_user", lambda _: AccessChecker([], []))
    resolve, sleep = socket.getaddrinfo, asyncio.sleep
    bench = JiraToolBench(monkeypatch)
    fake = socket.getaddrinfo
    host = urlsplit(bench.jira.site).hostname

    def resolved(name: Any, *args: Any, **kwargs: Any) -> Any:
        """The fake Jira answers every name lookup of the process, and the broker is a real one."""
        return fake(name, *args[:1]) if name == host else resolve(name, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", resolved)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    bench.jira.add_issue("ENG-1", summary="Log in", status={"name": "Done"})
    bench.jira.add_issue("ENG-2", summary="Log out", issuetype={"name": "Bug"})
    return bench


async def _run(bench: JiraToolBench, message: str, config: JiraAgentConfig | None = None) -> AgentTestRunner:
    runner = AgentTestRunner(agent_type=JiraAgent, agent_config=config or bench.config)
    start = UserMessageEvent(
        messages=[ChatMessage(content=message, role=MessageRole.USER)], user=fake_user(), locale="en"
    )
    async with runner.test_run(delay_before_stop=20) as topic:
        await runner.send_event_from_topic(topic=topic, start_event=start)
    assert not runner.has_exception_event
    seen = [type(observed.event).__name__ for observed in runner.observed_events]
    assert runner.has_event_of_class(StopEvent), f"the run never ended, saw {seen}"
    return runner


def _events(runner: AgentTestRunner, event_class: type) -> list[Any]:
    """The observer sees a control-and-display event once per subject; the control copy is the one that counts."""
    return [
        observed.event
        for observed in runner.observed_events
        if isinstance(observed.event, event_class) and observed.topic.event_type == AgentTopicManager.CONTROL_EVENT
    ]


@async_test
async def test_two_calls_side_by_side_and_typed_jql(bench: JiraToolBench):
    bench.writes("")
    bench.model.turns = [
        [("count_tickets", {"typed_jql": "project = ENG", "group_by": ["type"]}), ("find_tickets", {"request": "all"})],
        "For project = ENG there are 2 tickets.",
    ]

    runner = await _run(bench, "How many match project = ENG?")

    [stop] = _events(runner, StopEvent)
    assert isinstance(stop, LLMStopEvent)
    assert stop.output_messages[-1].content == "For project = ENG there are 2 tickets."
    assert stop.notes == []
    results = _events(runner, ToolResultEvent)
    assert {result.name for result in results} == {"count_tickets", "find_tickets"}
    assert not any(result.is_error for result in results)
    assert _events(runner, JiraQueryWrittenEvent) == []


@async_test
async def test_a_refusal(bench: JiraToolBench):
    bench.model.turns = [[("read_tickets", {"keys": ["SEC-1"]})], "I cannot read SEC-1."]

    runner = await _run(bench, "What is SEC-1 about?")

    [stop] = _events(runner, StopEvent)
    assert isinstance(stop, RefusalStopEvent)
    assert stop.reason == RefusalReason.UNKNOWN_VALUE


@async_test
async def test_a_stored_profile_without_the_setting_answers_without_the_tool_loop(bench: JiraToolBench):
    stored = bench.config.model_dump(exclude={"use_tool_loop", "tool_loop"})
    config = JiraAgentConfig.model_validate(stored)
    bench.writes('project = "ENG"')
    bench.model.turns = ["2 tickets."]

    runner = await _run(bench, "How many tickets are there?", config)

    [stop] = _events(runner, StopEvent)
    assert stop.output_messages[-1].content == "2 tickets."
    assert len(_events(runner, JiraQueryWrittenEvent)) == 1
    assert _events(runner, RunToolLoopEvent) == []
    assert "Rendered text of ENG-2" in str(bench.model.decisions[0])
