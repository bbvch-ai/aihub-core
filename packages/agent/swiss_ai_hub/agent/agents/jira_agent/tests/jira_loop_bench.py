"""A whole turn with tool loop mode in one process: the agent's own steps and those of the shared loop, called in the
order the dispatcher calls them."""

import logging
from typing import Any

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import (
    ChunkEvent,
    ConversationContextualizedEvent,
    LLMStopEvent,
    NoticeEvent,
    NoticeKind,
    RefusalStopEvent,
    ResponseSchema,
    ToolEvent,
    ToolLoopFinishedEvent,
    ToolLoopIterationEvent,
    ToolResultEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.testing.auth_utils import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.jira_agent.jira_agent import JiraAgent
from swiss_ai_hub.agent.agents.jira_agent.tests.in_memory_run_context import InMemoryRunContext
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tool_bench import JiraToolBench
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop

logger = logging.getLogger(__name__)
TOPIC = AgentInstanceTopic(
    agent_class="JiraAgent",
    agent_id="jira-test",
    thread_id="thread",
    display_id="display",
    run_id="run",
    event_type="control_event",
    event_name="ToolCallApprovedEvent",
    event_id="event",
)


class JiraLoopBench(JiraToolBench):
    """The model's turns are given in `model.turns`; the thread's context is kept from one turn to the next."""

    locale = "en"
    schema: ResponseSchema | None = None

    def turn_of(self, *turns: Any) -> None:
        self.model.turns = list(turns)

    async def run(self, *messages: str) -> LLMStopEvent | RefusalStopEvent:
        """The conversation so far: the user's messages with the answers between them."""
        roles = (MessageRole.USER, MessageRole.ASSISTANT)
        history = [ChatMessage(role=roles[index % 2], content=text) for index, text in enumerate(messages)]
        ctx = ConversationContextualizedEvent(history=history, query=messages[-1])
        self.run_context = InMemoryRunContext()
        if not hasattr(self, "thread_context"):
            self.thread_context = InMemoryRunContext()
        if self.schema:
            await self.run_context.set("response_schema", self.schema.model_dump(mode="json"))
        self.displayer.publisher.publish_event.reset_mock()
        started = await JiraAgent().start_loop_step(
            ctx, self.config, self.run_context, self.displayer, LocaleHandler(self.locale), user=fake_user()
        )
        if isinstance(started, Conversation.CompleteRequest):
            return started.stop
        completed = await self._looped(started, ctx)
        self.completed = completed
        return completed.stop or LLMStopEvent.model_validate(
            completed.answer.model_dump(exclude={"event_id", "created_at"})
        )

    async def _looped(self, request: Any, ctx: ConversationContextualizedEvent) -> Any:
        agent, config, t = JiraAgent(), self.config, LocaleHandler(self.locale)
        contexts = (self.run_context, self.thread_context)
        event = await ToolLoop.start_step(
            agent, request, config, config, config, *contexts, self.displayer, t, TOPIC, user=fake_user()
        )
        iterations, results = [], []
        while isinstance(event, ToolLoopIterationEvent):
            iterations.append(event)
            decided = await ToolLoop.decide_step(
                agent, event, config, config, *contexts, self.displayer, t, user=fake_user()
            )
            if isinstance(decided, ToolLoopFinishedEvent):
                event = decided
                break
            results += [await self._answered(call, request) for call in decided[1:]]
            event = await ToolLoop.join_step(agent, decided[0], results, config, config, self.run_context)
        return await agent.complete_loop_step(
            event, ctx, config, self.run_context, self.displayer, t, results or None, iterations, user=fake_user()
        )

    async def _answered(self, call: ToolEvent, request: Any) -> ToolResultEvent:
        agent, config, t = JiraAgent(), self.config, LocaleHandler(self.locale)
        approved = await ToolLoop.gate_step(agent, call, config, self.run_context, self.thread_context, t)
        if isinstance(approved, ToolResultEvent):
            return approved
        return await ToolLoop.run_function_step(
            agent, approved, request, config, config, self.displayer, t, TOPIC, self.run_context, user=fake_user()
        )

    @property
    def _published(self) -> list[Any]:
        return [call.args[0] for call in self.displayer.publisher.publish_event.call_args_list]

    @property
    def streamed(self) -> str:
        return "".join(event.content for event in self._published if isinstance(event, ChunkEvent))

    @property
    def notices(self) -> list[tuple[NoticeKind, str]]:
        return [(event.kind, event.message) for event in self._published if isinstance(event, NoticeEvent)]

    @staticmethod
    def text_of(stop: LLMStopEvent | RefusalStopEvent) -> str:
        return stop.output_messages[-1].content or ""
