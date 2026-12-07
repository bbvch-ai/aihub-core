"""An agent called as a tool has no one to ask: A -> B (agent tool) -> C (an approval-gated tool of B's).

B's run shows nothing to anyone, so an approval it asked for would never come. B is not offered C's gated tool, answers
without it, and A's model reads B's answer instead of a failure."""

import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.agents import AgentRef
from swiss_ai_hub.core.events import EventSpecs
from swiss_ai_hub.core.events.agent import (
    ExceptionEvent,
    LLMEvent,
    LLMStopEvent,
    Message,
    ToolApprovalRequestEvent,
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
from swiss_ai_hub.core.topic_managers import AgentTopicManager

from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant import AgentAskingAssistant
from playground.minimal_workflow.agent_tools_workflow.agent_asking_assistant_config import AgentAskingAssistantConfig
from playground.minimal_workflow.agent_tools_workflow.number_doubling_agent.number_doubling_agent import (
    NumberDoublingAgent,
)
from playground.minimal_workflow.agent_tools_workflow.tests.test_agent_tools_workflow import (
    DOUBLER,
    DOUBLER_TOOL,
    MODEL,
    WORKER_USERS,
    _doubler,
    _message,
    _user,
)
from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities import AgentToolChoice, AgentToolsConfig, ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agents import OfferedAgents
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher
from swiss_ai_hub.agent.runners.agent_test_runner import AgentTestRunner


class ChainedAssistant(AgentAskingAssistant):
    """B: a second tool-loop assistant, its own class so its dispatcher is its own."""


B = AgentRef(agent_class="ChainedAssistant", agent_id="assistant_b")
B_TOOL = OfferedAgents._tool_name("ask_agent", CallableAgent.model_construct(**B.model_dump()))
BLUEPRINTS: dict[str, type[Agent]] = {"ChainedAssistant": ChainedAssistant, "NumberDoublingAgent": NumberDoublingAgent}


class PreferringModel:
    """Calls C's typed tool when offered (B's turn), else B's tool (A's turn), then answers with what it was told."""

    async def turn(self, messages: list[ChatMessage], tools: list[dict] | None, *_: Any, **__: Any) -> LLMEvent:
        names = [tool["function"]["name"] for tool in tools or []]
        told = [message.content for message in messages if message.role == MessageRole.TOOL]
        pick = DOUBLER_TOOL if DOUBLER_TOOL in names else (B_TOOL if B_TOOL in names else None)
        if pick and not told:
            arguments = {"number": 21} if pick == DOUBLER_TOOL else {"message": "Double 21"}
            call = {
                "id": f"call-{pick}",
                "type": "function",
                "function": {"name": pick, "arguments": json.dumps(arguments)},
            }
            reply = Message(role="assistant", contents=[], tool_calls=[call])
        else:
            reply = Message.from_string(role="assistant", content=f"Told: {told[-1]}" if told else "No one to ask.")
        return LLMEvent(input_messages=[], output_messages=[reply], chat_model_name=MODEL)


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    seen: list[tuple[str, Any]] = []
    original = AgentDispatcher.publish_event

    async def spy(self, event, topic):
        seen.append((topic.agent_class, event))
        return await original(self, event, topic)

    monkeypatch.setattr(AgentDispatcher, "publish_event", spy)
    return seen


@pytest.fixture(autouse=True)
def setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ToolLoop, "_turn", staticmethod(PreferringModel().turn))
    monkeypatch.setattr(
        LiteLLMModelInfo,
        "all_models",
        staticmethod(lambda: {"data": [{"model_name": MODEL, "model_info": {"max_input_tokens": 32000}}]}),
    )
    rules = {WORKER_USERS: {f"aihub.user.agent.{agent.agent_class}.{agent.agent_id}" for agent in (B, DOUBLER)}}
    monkeypatch.setattr(
        RoleEntity,
        "get_access_rules_for_roles",
        AsyncMock(
            side_effect=lambda role_names, tenant_id: set().union(*(rules.get(name, set()) for name in role_names))
        ),
    )


def _runner(agent_type: type[Agent], agent_id: str, agent_tools: AgentToolsConfig) -> AgentTestRunner:
    config = AgentAskingAssistantConfig(
        agent_id=agent_id,
        agent_class=agent_type.__name__,
        name=LocaleString(en=agent_id),
        description=LocaleString(en="Asks agents"),
        llm=LLMConfig(model_name=MODEL),
        agent_tools=agent_tools,
    )
    return AgentTestRunner(agent_type=agent_type, agent_config=config)


@asynccontextmanager
async def _online(runner: AgentTestRunner, *agents: AgentRef) -> AsyncGenerator[None]:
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
        name="CallableAgentsStubDelegatedApproval",
        nc=runner.nc,
        subject=AgentTopicManager().get_callable_agents_rpc_subject(),
        request_cls=ListCallableAgentsRequest,
        handler=listed,
    )
    await responder.start()
    try:
        yield
    finally:
        await responder.stop()


async def _run_chain(b_tools: AgentToolsConfig, published: list[tuple[str, Any]]) -> ToolResultEvent:
    """A's model asks B, whose model calls C's typed tool when it is offered; the tool result A's model reads."""
    a = _runner(
        AgentAskingAssistant, "assistant_a", AgentToolsConfig(only_listed=True, agents=[AgentToolChoice(agent=B)])
    )
    b = _runner(ChainedAssistant, B.agent_id, b_tools)
    doubler = _doubler()
    async with doubler.test_run(), b.test_run(), a.test_run() as topic, _online(a, B, DOUBLER):
        await a.send_event_from_topic(start_event=_message(_user(WORKER_USERS)), topic=topic)
        await a.wait_for_event(LLMStopEvent, timeout=60)

    b_events = [event for agent_class, event in published if agent_class == "ChainedAssistant"]
    assert not any(isinstance(event, ExceptionEvent | ToolApprovalRequestEvent) for event in b_events)
    result = a.get_event_of_class(ToolResultEvent)
    assert (result.name, result.is_error) == (B_TOOL, False)
    return result


@pytest.mark.asyncio
async def test_a_delegated_run_is_not_offered_an_unlisted_agent_s_typed_start_event(published):
    assert (await _run_chain(AgentToolsConfig(), published)).content == "No one to ask."


@pytest.mark.asyncio
async def test_a_delegated_run_is_not_offered_a_listed_agent_that_needs_approval(published):
    gated = AgentToolChoice(agent=DOUBLER, approval=ToolApprovalPolicy.EVERY_CALL)
    assert (await _run_chain(AgentToolsConfig(agents=[gated]), published)).content == "No one to ask."


@pytest.mark.asyncio
async def test_a_delegated_run_still_uses_a_listed_agent_that_never_asks(published):
    trusted = AgentToolChoice(agent=DOUBLER, approval=ToolApprovalPolicy.NEVER)
    assert (await _run_chain(AgentToolsConfig(agents=[trusted]), published)).content.startswith("Told: ")
