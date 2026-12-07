"""The assistant asks another agent through its tool loop, on real NATS and Valkey: the online agents come over the
request the API answers, the asking user's roles decide which are offered, and the asked agent's answer, failure or
silence is what the model reads next. The model is scripted: it calls the first tool it is offered with 21 (as a
message, or as the structured agent's `number`), then answers with what it was told."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.agents import AgentConfig, AgentRef
from swiss_ai_hub.core.auth import TenantIdentity, UserIdentity
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.events.agent import (
    AgentInTheLoop,
    DelegatedProgressEvent,
    LLMEvent,
    LLMStopEvent,
    Message,
    ToolApprovalRequestEvent,
    ToolApprovalResponseEvent,
    ToolLoopIterationEvent,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import LiteLLMModelInfo, LLMConfig
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.persistence import RoleEntity
from swiss_ai_hub.core.responder import NCResponder
from swiss_ai_hub.core.rpc import (
    CallableAgent,
    CallableStartEvent,
    ListCallableAgentsRequest,
    ListCallableAgentsResponse,
)
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topic_managers import AgentTopicManager

from playground.minimal_workflow.agent_in_the_loop_workflow.worker_agent.worker_agent import WorkerAgent
from playground.minimal_workflow.agent_in_the_loop_workflow.worker_agent.worker_agent_config import WorkerAgentConfig
from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant import AgentAskingAssistant
from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant_config import AgentAskingAssistantConfig
from playground.minimal_workflow.agent_tools_workflow.number_doubling_agent.number_doubling_agent import (
    NumberDoublingAgent,
)
from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities import AgentToolChoice, AgentToolsConfig, ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agents import OfferedAgents
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner

MODEL = "text-generation/test"
WORKER = AgentRef(agent_class="WorkerAgent", agent_id="worker_agent")
WORKER_TOOL = OfferedAgents._tool_name("ask_agent", CallableAgent.model_construct(**WORKER.model_dump()))
DOUBLER = AgentRef(agent_class="NumberDoublingAgent", agent_id="doubler")
DOUBLER_LISTED = AgentToolsConfig(agents=[AgentToolChoice(agent=DOUBLER, approval=ToolApprovalPolicy.NEVER)])
DOUBLER_TOOL = OfferedAgents._tool_name(
    "ask_agent", CallableAgent.model_construct(**DOUBLER.model_dump()), "DoubleNumberEvent"
)
WORKER_USERS = "worker-users"
BLUEPRINTS: dict[str, type[Agent]] = {"WorkerAgent": WorkerAgent, "NumberDoublingAgent": NumberDoublingAgent}


class ScriptedModel:
    """Stands in for the loop's model turn."""

    def __init__(self) -> None:
        self.number: Any = 21

    async def turn(self, messages: list[ChatMessage], tools: list[dict] | None, *_: Any, **__: Any) -> LLMEvent:
        names = [tool["function"]["name"] for tool in tools or []]
        told = [message.content for message in messages if message.role == MessageRole.TOOL]
        if names and not told:
            arguments = {"number": self.number} if names[0] == DOUBLER_TOOL else {"message": str(self.number)}
            call = {
                "id": "call-1",
                "type": "function",
                "function": {"name": names[0], "arguments": json.dumps(arguments)},
            }
            reply = Message(role="assistant", contents=[], tool_calls=[call])
        else:
            reply = Message.from_string(role="assistant", content=f"Told: {told[-1]}" if told else "No one to ask.")
        return LLMEvent(input_messages=[], output_messages=[reply], chat_model_name=MODEL)


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> ScriptedModel:
    scripted = ScriptedModel()
    monkeypatch.setattr(ToolLoop, "_turn", staticmethod(scripted.turn))
    monkeypatch.setattr(
        LiteLLMModelInfo,
        "all_models",
        staticmethod(lambda: {"data": [{"model_name": MODEL, "model_info": {"max_input_tokens": 32000}}]}),
    )
    return scripted


@pytest.fixture(autouse=True)
def roles(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one role this test knows lets its holder use the worker; the real access checker decides the rest."""
    rules = {WORKER_USERS: {f"aihub.user.agent.{agent.agent_class}.{agent.agent_id}" for agent in (WORKER, DOUBLER)}}
    monkeypatch.setattr(
        RoleEntity,
        "get_access_rules_for_roles",
        AsyncMock(
            side_effect=lambda role_names, tenant_id: set().union(*(rules.get(name, set()) for name in role_names))
        ),
    )


def _user(*roles: str) -> UserIdentity:
    tenant = TenantIdentity(id="__agent_tools_tenant__", name="Agent Tools Tenant", access_rules=["aihub.user.>"])
    return fake_user().model_copy(update={"roles": list(roles), "acting_within_tenant": tenant})


def _assistant(agent_tools: AgentToolsConfig) -> AgentTestRunner:
    config = AgentAskingAssistantConfig(
        agent_id="assistant",
        agent_class=AgentAskingAssistant.__name__,
        name=LocaleString(en="Assistant"),
        description=LocaleString(en="Asks agents"),
        llm=LLMConfig(model_name=MODEL),
        agent_tools=agent_tools,
    )
    return AgentTestRunner(agent_type=AgentAskingAssistant, agent_config=config)


def _worker() -> AgentTestRunner:
    config = WorkerAgentConfig(
        agent_id=WORKER.agent_id,
        agent_class=WORKER.agent_class,
        name=LocaleString(en="Worker"),
        description=LocaleString(en="Doubles a number"),
    )
    return AgentTestRunner(agent_type=WorkerAgent, agent_config=config)


def _doubler() -> AgentTestRunner:
    config = AgentConfig(
        agent_id=DOUBLER.agent_id,
        agent_class=DOUBLER.agent_class,
        name=LocaleString(en="Doubler"),
        description=LocaleString(en="Doubles a number"),
    )
    return AgentTestRunner(agent_type=NumberDoublingAgent, agent_config=config)


@asynccontextmanager
async def _online(assistant: AgentTestRunner, *agents: AgentRef) -> AsyncGenerator[None]:
    """Answers the request for the online agents as the API would, with the start events each blueprint announces."""

    async def listed(_request: ListCallableAgentsRequest, _subject: str) -> ListCallableAgentsResponse:
        return ListCallableAgentsResponse(
            agents=[
                CallableAgent(
                    agent_class=agent.agent_class,
                    agent_id=agent.agent_id,
                    name=LocaleString(en=agent.agent_id),
                    description=LocaleString(en="Doubles a number"),
                    is_conversational=UserMessageEvent in BLUEPRINTS[agent.agent_class].get_start_events(),
                )
                for agent in agents
            ],
            start_events={
                agent.agent_class: [
                    CallableStartEvent.from_specs(EventSpecs.from_event_class(event))
                    for event in BLUEPRINTS[agent.agent_class].get_start_events()
                ]
                for agent in agents
            },
        )

    responder = NCResponder(
        name="CallableAgentsStub",
        nc=assistant.nc,
        subject=AgentTopicManager().get_callable_agents_rpc_subject(),
        request_cls=ListCallableAgentsRequest,
        handler=listed,
    )
    await responder.start()
    try:
        yield
    finally:
        await responder.stop()


def _message(user: UserIdentity) -> UserMessageEvent:
    return UserMessageEvent(user=user, messages=[ChatMessage(role=MessageRole.USER, content="Double 21 for me.")])


def _offered(assistant: AgentTestRunner) -> list[str]:
    """The tools this run's first turn was offered, read from its own events rather than the model's turns, which
    may serve an earlier run's events the broker still delivers."""
    return [tool.name for tool in assistant.get_event_of_class(ToolLoopIterationEvent).state.tools]


def _answer(assistant: AgentTestRunner) -> str:
    return assistant.get_event_of_class(LLMStopEvent).answer_text()


@pytest.mark.asyncio
async def test_the_model_asks_the_worker_and_answers_with_what_it_said(model: ScriptedModel):
    worker, assistant = _worker(), _assistant(AgentToolsConfig())
    async with worker.test_run(), assistant.test_run() as topic, _online(assistant, WORKER):
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    progress = [event.event for event in assistant.observed_events if isinstance(event.event, DelegatedProgressEvent)]
    result = assistant.get_event_of_class(ToolResultEvent)
    assert _offered(assistant) == [WORKER_TOOL]
    assert (result.name, result.is_error) == (WORKER_TOOL, False)
    assert _answer(assistant) == "Told: The doubled number is 42."
    assert {event.tool_call_id for event in progress} == {"call-1"}


@pytest.mark.asyncio
async def test_a_user_whose_roles_do_not_reach_the_worker_is_never_offered_it(model: ScriptedModel):
    assistant = _assistant(AgentToolsConfig())
    async with assistant.test_run() as topic, _online(assistant, WORKER):
        await assistant.send_event_from_topic(start_event=_message(_user()), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    assert _offered(assistant) == []
    assert not assistant.has_event_of_class(AgentInTheLoop.request)
    assert _answer(assistant) == "No one to ask."


@pytest.mark.asyncio
async def test_a_profile_listing_other_agents_only_offers_none_of_the_worker(model: ScriptedModel):
    other = AgentToolChoice(agent=AgentRef(agent_class="WorkerAgent", agent_id="other_worker"))
    assistant = _assistant(AgentToolsConfig(only_listed=True, agents=[other]))
    async with assistant.test_run() as topic, _online(assistant, WORKER):
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    assert _offered(assistant) == []


@pytest.mark.asyncio
async def test_a_worker_listed_online_that_never_answers_comes_back_as_an_error(model: ScriptedModel):
    assistant = _assistant(AgentToolsConfig(timeout_seconds=10))
    async with assistant.test_run() as topic, _online(assistant, WORKER):
        await assistant.ensure_dependent_agent_stream(WORKER.agent_class)
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=40)

    result = assistant.get_event_of_class(ToolResultEvent)
    assert assistant.has_event_of_class(AgentInTheLoop.timeout)
    assert result.is_error
    assert _answer(assistant).startswith("Told: ")
    assert "10" in result.content


@pytest.mark.asyncio
async def test_a_worker_that_needs_approval_runs_once_the_user_approves(model: ScriptedModel):
    approved = AgentToolChoice(agent=WORKER, approval=ToolApprovalPolicy.EVERY_CALL)
    user = _user(WORKER_USERS)
    worker, assistant = _worker(), _assistant(AgentToolsConfig(agents=[approved]))
    async with worker.test_run(), assistant.test_run() as topic, _online(assistant, WORKER):
        await assistant.send_event_from_topic(start_event=_message(user), topic=topic)
        request = await assistant.wait_for_event(ToolApprovalRequestEvent, timeout=30)
        assert not assistant.has_event_of_class(AgentInTheLoop.request)
        await assistant.send_event_from_topic(
            start_event=ToolApprovalResponseEvent(response=True, request_event=request, responded_by=user.id),
            topic=topic,
        )
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    assert request.name == WORKER_TOOL
    assert _answer(assistant) == "Told: The doubled number is 42."


@pytest.mark.asyncio
async def test_the_model_starts_a_structured_agent_with_typed_inputs_and_reads_its_typed_result(model: ScriptedModel):
    doubler, assistant = _doubler(), _assistant(DOUBLER_LISTED)
    async with doubler.test_run(), assistant.test_run() as topic, _online(assistant, DOUBLER):
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    request = assistant.get_event_of_class(AgentInTheLoop.request)
    assert _offered(assistant) == [DOUBLER_TOOL]
    assert request.start_event.event_name == "DoubleNumberEvent"
    assert _answer(assistant) == 'Told: {"result": 42}'


@pytest.mark.asyncio
async def test_a_typed_start_event_of_an_unlisted_agent_waits_for_the_user_s_approval(model: ScriptedModel):
    assistant = _assistant(AgentToolsConfig())
    async with assistant.test_run() as topic, _online(assistant, DOUBLER):
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(ToolApprovalRequestEvent, timeout=30)

    assert not assistant.has_event_of_class(AgentInTheLoop.request)


@pytest.mark.asyncio
async def test_inputs_that_do_not_fit_never_start_the_structured_agent(model: ScriptedModel):
    model.number = "twenty-one"
    assistant = _assistant(DOUBLER_LISTED)
    async with assistant.test_run() as topic, _online(assistant, DOUBLER):
        await assistant.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await assistant.wait_for_event(LLMStopEvent, timeout=30)

    result = assistant.get_event_of_class(ToolResultEvent)
    assert not assistant.has_event_of_class(AgentInTheLoop.request)
    assert result.is_error and "number" in result.content
