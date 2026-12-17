"""The blueprint end to end on the real dispatcher: a chat message or a delegated request in, an answer or a refusal
out.

Needs the dev stack (NATS + Valkey) but neither Jira nor a model: the Jira session, the query and answer models and
the conversation's own model calls (title, follow-ups) are stubbed. Marked self_hosted so the lean CI skips it.
"""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import (
    AgentDelegation,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopResponseEvent,
    ChunkEvent,
    ExceptionEvent,
    LLMStopEvent,
    RefusalReason,
    RefusalStopEvent,
    ThoughtEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraTicket, JiraTicketSearch, JiraVersion
from swiss_ai_hub.core.testing import async_test
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.jira_agent import JiraAgent, JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource
from swiss_ai_hub.agent.agents.jira_agent.tests.fake_jira_session import FakeJiraSession
from swiss_ai_hub.agent.agents.jira_agent.tests.recording_answer_model import RecordingAnswerModel
from swiss_ai_hub.agent.agents.jira_agent.tests.scripted_query_model import ScriptedQueryModel
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner

pytestmark = pytest.mark.self_hosted

_CONVERSATION = "swiss_ai_hub.agent.capabilities.conversation.conversation"
_FILTER = 'labels = "customer-visible"'
_CONDITION = 'fixVersion = "2.0"'
_VERSIONS = [JiraVersion(id="10010", name="2.0", project="ALPHA"), JiraVersion(id="10020", name="3.0", project="ALPHA")]
_TICKETS = [
    JiraTicket(
        key=key,
        url=f"https://jira.example.com/browse/{key}",
        project="ALPHA",
        issue_type=issue_type,
        summary=f"Summary of {key}",
        description=f"What {key} changes.",
        fix_versions=["2.0"],
    )
    for key, issue_type in (("ALPHA-101", "Story"), ("ALPHA-102", "Bug"), ("ALPHA-103", "Bug"))
]
_NOTES = ["## Release notes 2.0\n\n", "- PDF export ([ALPHA-101](https://jira.example.com/browse/ALPHA-101)).\n"]


class _Model(ScriptedQueryModel, RecordingAnswerModel):
    """One model for both steps, as the profile configures one: it reads the query, then streams the answer. Both
    keep their prompts in one list, the query's first."""

    def __init__(self, reading: JqlReading, deltas: list[str], failure: Exception | None = None):
        ScriptedQueryModel.__init__(self, reading)
        RecordingAnswerModel.__init__(self, deltas)
        self.failure = failure

    async def astream_chat(self, messages: list[ChatMessage], **kwargs: Any) -> AsyncIterator[Any]:
        if self.failure:
            raise self.failure
        return await RecordingAnswerModel.astream_chat(self, messages, **kwargs)


class _Platform:
    def __init__(self) -> None:
        self.session = FakeJiraSession(versions=_VERSIONS, tickets=_TICKETS)
        self.model = _Model(JqlReading(condition=_CONDITION, source=JqlSource.GENERATED), _NOTES)
        self.follow_up_answers: list[list[ChatMessage]] = []


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Platform]:
    stubbed = _Platform()

    async def generate_title(*_: Any, **__: Any) -> None:
        return None

    async def generate_follow_up_questions(chat_messages, llm_config, displayer, t, user) -> None:
        stubbed.follow_up_answers.append(chat_messages)

    @asynccontextmanager
    async def session(connection: JiraConnectionConfig, project_keys: list[str]) -> AsyncIterator[FakeJiraSession]:
        yield stubbed.session

    @asynccontextmanager
    async def model(self: LLMConfig, displayer: Any, extra_headers: Any = None, user: Any = None) -> AsyncIterator[Any]:
        yield stubbed.model

    monkeypatch.setattr(f"{_CONVERSATION}.generate_title", generate_title)
    monkeypatch.setattr(f"{_CONVERSATION}.generate_follow_up_questions", generate_follow_up_questions)
    monkeypatch.setattr(LLMConfig, "cost_reporting_llm", model)
    monkeypatch.setattr(LLMConfig, "get_model_info", lambda self: {"model_info": {"max_input_tokens": 91824}})
    monkeypatch.setattr(JiraTicketSearch, "session", session)
    yield stubbed


def _config() -> JiraAgentConfig:
    return JiraAgentConfig(
        agent_id="jira_test",
        name=LocaleString(en="Test Jira Assistant"),
        description=LocaleString(en="Answers from Jira."),
        llm=LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        jira=JiraConnectionConfig(base_url="https://jira.example.com", deployment="data_center", api_token="secret"),
        project_keys=["ALPHA"],
        mandatory_filter=_FILTER,
    )


def _delegation() -> AgentDelegation:
    return AgentDelegation(
        caller=AgentInstanceTopic(
            agent_class="UniversalAgent",
            agent_id="assistant",
            thread_id="caller-thread",
            display_id="caller-display",
            run_id="caller-run",
            event_type="control_event",
            event_name="StartEvent",
            event_id="event",
        ),
        request_event_id="request",
        depth=1,
        response_event_names=AgentInTheLoopResponseEvent.parent_event_names_from_class(),
        exception_event_names=AgentInTheLoopExceptionEvent.parent_event_names_from_class(),
    )


async def _run(message: str, delegated_by: AgentDelegation | None = None) -> AgentTestRunner:
    runner = AgentTestRunner(agent_type=JiraAgent, agent_config=_config())
    start = UserMessageEvent(
        messages=[ChatMessage(content=message, role=MessageRole.USER)],
        user=fake_user(),
        locale="en",
        delegated_by=delegated_by,
    )
    async with runner.test_run(delay_before_stop=30) as topic:
        await runner.send_event_from_topic(topic=topic, start_event=start)
    assert runner.has_stop_event or runner.has_exception_event, "the run did not end"
    return runner


def _stop(runner: AgentTestRunner) -> LLMStopEvent:
    """The event the run ended on, checked against what the chat was streamed."""
    assert not runner.has_exception_event
    stops = {stop.event_id: stop for stop in runner.get_events_of_class(LLMStopEvent)}
    assert len(stops) == 1, "a control-and-display event is observed on both subjects, but once per id"
    stop = next(iter(stops.values()))
    streamed = "".join(chunk.content for chunk in runner.get_events_of_class(ChunkEvent, exact=True))
    assert streamed == stop.output_messages[0].content
    return stop


def _thoughts(runner: AgentTestRunner) -> str:
    return "\n".join(thought.reasoning_content for thought in runner.get_events_of_class(ThoughtEvent))


@async_test
async def test_a_request_is_answered_from_every_ticket_its_condition_selects(platform: _Platform):
    runner = await _run("What changed in 2.0?")

    stop = _stop(runner)
    assert not isinstance(stop, RefusalStopEvent)
    assert stop.output_messages[0].content == "".join(_NOTES)
    assert platform.session.searched == [[_FILTER, _CONDITION]]
    written = runner.get_events_of_class(JiraQueryWrittenEvent)
    assert written and written[0].condition == _CONDITION
    assert f"Query: {_CONDITION}" in _thoughts(runner)
    assert "Read 3 tickets from Jira." in _thoughts(runner)
    sent = platform.model.prompts[-1][0].content or ""
    assert all(f'<TICKET key="{ticket.key}"' in sent for ticket in _TICKETS)
    assert "<TICKET" not in str(written[0].model_dump())
    assert platform.follow_up_answers and platform.follow_up_answers[0][-1].content == "".join(_NOTES)


@async_test
async def test_a_delegated_request_with_no_matches_ends_with_its_reason(platform: _Platform):
    platform.session = FakeJiraSession(versions=_VERSIONS, tickets=[])

    runner = await _run("Open bugs in 3.0", delegated_by=_delegation())

    stop = _stop(runner)
    assert isinstance(stop, RefusalStopEvent)
    assert stop.reason == RefusalReason.NO_MATCHES
    assert "ALPHA" in stop.output_messages[0].content


@async_test
async def test_a_model_failure_while_answering_ends_in_an_exception_event(platform: _Platform):
    platform.model = _Model(
        JqlReading(condition=_CONDITION, source=JqlSource.GENERATED), _NOTES, failure=RuntimeError("gateway down")
    )

    runner = await _run("What changed in 2.0?")

    assert runner.has_exception_event
    assert not runner.get_events_of_class(LLMStopEvent)
    assert runner.get_events_of_class(ExceptionEvent)


@async_test
async def test_an_empty_answer_that_was_not_cut_off_ends_in_an_exception_event(
    platform: _Platform, caplog: pytest.LogCaptureFixture
):
    """Nothing to show and no output limit to blame: a failure the user must see, never an empty success."""
    platform.model = _Model(JqlReading(condition=_CONDITION, source=JqlSource.GENERATED), [""])

    with caplog.at_level(logging.ERROR):
        runner = await _run("What changed in 2.0?")

    assert runner.has_exception_event
    assert not runner.get_events_of_class(LLMStopEvent)
    assert len({event.event_id for event in runner.get_events_of_class(ExceptionEvent)}) == 1
    assert "stopped (stop) without text" in caplog.text, "the step failed on the empty answer, not on something else"
