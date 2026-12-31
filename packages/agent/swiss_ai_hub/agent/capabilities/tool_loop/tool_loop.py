import json
import logging
from typing import Any, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import AccessChecker, UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    LLMEvent,
    Message,
    NoticeKind,
    ResponseSchema,
    RunToolLoopEvent,
    TextContent,
    ToolApprovalRequestEvent,
    ToolApprovalResponseEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolDefinition,
    ToolEvent,
    ToolLoopFinishedEvent,
    ToolLoopIterationEvent,
    ToolLoopMode,
    ToolLoopState,
    ToolLoopStatusEvent,
    ToolResultEvent,
)
from swiss_ai_hub.core.generative_ai import ReasoningFreeChat
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.rpc import CallableAgentsClient
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.capability import Capability
from swiss_ai_hub.agent.capabilities.conversation.conversation_fields import ConversationFields
from swiss_ai_hub.agent.capabilities.conversation.structured_answer import StructuredAnswer
from swiss_ai_hub.agent.capabilities.requested_features import RequestedFeatures
from swiss_ai_hub.agent.capabilities.requested_response_schema import RequestedResponseSchema
from swiss_ai_hub.agent.capabilities.tool_loop.earlier_tool_turns import EarlierToolTurns
from swiss_ai_hub.agent.capabilities.tool_loop.empty_answer_error import EmptyAnswerError
from swiss_ai_hub.agent.capabilities.tool_loop.pending_tool_approvals import PendingToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.request_changes import RequestChanges
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_coverage import ToolApprovalCoverage
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_prompt import ToolApprovalPrompt
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_availability import ToolAvailability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_call_purpose import ToolCallPurpose
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_condenser import ToolLoopCondenser
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.capabilities.tool_loop.tool_set import ToolSet
from swiss_ai_hub.agent.capabilities.tool_loop.user_text import UserText
from swiss_ai_hub.agent.capabilities.tool_loop.withheld_tools import WithheldTools
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.precondition import precondition
from swiss_ai_hub.agent.workflow.decorators.step import step

logger = logging.getLogger(__name__)

CITE_SOURCES_KEY = "tool_loop:cite_sources"
DECLINED_KEY = "tool_loop:declined:{tool}"


@precondition()
async def runs_in_the_loop(call: ToolCallApprovedEvent) -> bool:
    return call.kind == "function"


@precondition()
async def fits_the_prompt(iteration: ToolLoopIterationEvent) -> bool:
    return not iteration.state.needs_condensing


@precondition()
async def outgrew_the_prompt(iteration: ToolLoopIterationEvent) -> bool:
    return iteration.state.needs_condensing


@precondition()
async def every_call_answered(
    decided: ToolCallsDecidedEvent, results: list[ToolResultEvent], iterations: list[ToolLoopIterationEvent]
) -> bool:
    """Joins once per iteration: the calls are all answered and no later iteration of the loop started from them."""
    answered = {result.tool_call_id for result in results}
    already_joined = any(
        iteration.state.loop == decided.state.loop and iteration.state.iteration > decided.state.iteration
        for iteration in iterations
    )
    return not already_joined and set(decided.tool_call_ids) <= answered


class ToolLoop(Capability):
    """
    The model decides which tools of one of the blueprint's tool sets to use, runs them and decides again, until it
    is done:

    - `tools.run(history, mode)` on a set declared with `tools = ToolLoop.over(...)` is answered with
      `ToolLoopFinishedEvent`. In `ANSWER` mode it carries the model's reply, for `Conversation.complete(...)`; in
      `GATHER` mode the tool results as a context block, for `Conversation.compose(...)` and the blueprint's own
      answer. `tools.route(history)` is one gathering decision.

    Capability tools run their capability's own sub-workflow, with the same events as an explicit call; LlamaIndex
    tools and tool specs run here. The profile and the chat toggles the user switched on narrow a set per message,
    and gathering with nothing left ends without a model call. Every decision, approval, call and result is an
    event, and each carries the loop's name, so a blueprint may run several of its sets one after another.
    """

    calls: ClassVar[dict] = {RunToolLoopEvent: (ToolLoopFinishedEvent,)}
    required_config: ClassVar[type[ToolLoopFields]] = ToolLoopFields

    TICKET_SITE_KEY: ClassVar[str] = "tool_loop:ticket_site"
    """Where a blueprint keeps, in the run's context, the address of the Jira its answers link to; a link to a ticket
    whose address the model made up gets this one as the answer streams."""

    EARLIER_TURNS_SCOPE_KEY: ClassVar[str] = "tool_loop:earlier_turns_scope"
    """Where a blueprint keeps, in the run's context, the scope of `EarlierToolTurns`, if it needs one."""

    RunRequest = RunToolLoopEvent
    Finished = ToolLoopFinishedEvent

    @staticmethod
    def over(*tools: Any) -> ToolSet:
        return ToolSet.of(tools)

    @classmethod
    def published_config[TConfig: AgentConfig](cls, config: TConfig, blueprint: type[Agent]) -> TConfig:
        """The loop's form offers the blueprint's own tools, which only the blueprint knows. Settings of a class of
        their own bring their own form, or plain values, which are published nowhere."""
        if not isinstance(config, ToolLoopFields):
            return config
        names = list(dict.fromkeys(name for tool_set in blueprint.tool_sets() for name in tool_set.names()))
        defaults = {
            name: ToolApprovals.policy(name, blueprint.tool_set_offering(name).options(name), ToolLoopConfig())
            for name in names
        }
        return config.model_copy(update={"tool_loop": type(config.tool_loop).as_form(names, defaults)})

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.start.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.start.description"),
        icon="mdi:toolbox-outline",
    )
    async def start_step(
        agent: Agent,
        request: RunToolLoopEvent,
        loop: ToolLoopFields,
        conversation: ConversationFields,
        agent_config: AgentConfig,
        run_context: RunContext,
        thread_context: ThreadContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
        topic: AgentInstanceTopic,
        user: UserIdentity | None = None,
        access: AccessChecker | None = None,
        callable_agents: CallableAgentsClient | None = None,
    ) -> ToolLoopIterationEvent | ToolLoopFinishedEvent:
        """Work out which tools are on offer for this message; gathering with nothing to offer ends right away.

        Earlier answers get their tool calls and results back, which the chat client does not send."""
        context = await ToolLoop._context(request, agent_config, displayer, t, user, access, topic, run_context)
        context.callable_agents = callable_agents
        offered, withheld = await ToolLoop._offered(agent, request, loop, context, run_context)
        if not offered and request.mode == ToolLoopMode.GATHER:
            return ToolLoopFinishedEvent(loop=request.loop)
        await run_context.set(CITE_SOURCES_KEY, request.cite_sources)
        history = [Message.from_llama_index(message) for message in request.history]
        earlier = await ToolLoop._earlier_turns(request.loop, run_context, thread_context)
        messages = withheld.into(await earlier.restore(history), t)
        state = ToolLoopState(
            loop=request.loop,
            messages=messages,
            question=EarlierToolTurns.last_question(history),
            tools=offered,
            mode=request.mode,
            max_iterations=request.max_iterations,
            cite_sources=request.cite_sources,
            hands_back_results=request.hands_back_results,
            needs_condensing=ToolLoopCondenser.outgrown(
                messages, offered, conversation.input_budget, conversation.llm.token_counter
            ),
        )
        return ToolLoopIterationEvent(state=ToolLoopCondenser.within_an_event(state))

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.decide.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.decide.description"),
        icon="mage:light-bulb",
        precondition=fits_the_prompt,
    )
    async def decide_step(
        agent: Agent,
        iteration: ToolLoopIterationEvent,
        conversation: ConversationFields,
        loop: ToolLoopFields,
        run_context: RunContext,
        thread_context: ThreadContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> list[ToolCallsDecidedEvent | ToolEvent] | ToolLoopFinishedEvent:
        """Ask the model to answer or to call tools; at the loop's limits it must answer with what it has.

        A tool the user declined is no longer offered in this run, since models ask for it again regardless of being
        told not to, and the user would be prompted until they gave in. Offered no tools, for whatever reason, the
        model sees the earlier tool turns as plain text and is told to answer now.
        """
        state = iteration.state
        exhausted = ToolLoop._exhausted(state, loop)
        if state.mode == ToolLoopMode.GATHER:
            await ToolLoop._status(displayer, state, t, "stopped_early" if exhausted else "deciding", done=exhausted)
            if exhausted:
                earlier = await ToolLoop._earlier_turns(state.loop, run_context, thread_context)
                await earlier.keep(state.question, state.messages)
                return ToolLoopFinishedEvent(loop=state.loop, block=state.gathered, stopped_early=True)

        available = [
            tool for tool in state.tools if not await run_context.get(DECLINED_KEY.format(tool=tool.name), False)
        ]
        tools = [tool.to_openai() for tool in available] if available and not exhausted else None
        gathers = state.mode == ToolLoopMode.GATHER
        seen, unseen = (state.messages, "") if gathers else ToolLoop._without_unseen_text(state.messages)
        history = ToolLoop._tool_turns_as_text(seen) if tools is None else seen
        messages = [message.to_llama_index() for message in history]
        if notes := ToolLoop._notes(tools is not None, exhausted, unseen, t):
            # A user turn: chat templates such as Qwen's reject any system message after the first.
            messages.append(ChatMessage(role=MessageRole.USER, content="\n\n".join(notes)))
        requested = (
            await RequestedResponseSchema.of(run_context, type(agent)) if state.mode == ToolLoopMode.ANSWER else None
        )
        ticket_site = await run_context.get(ToolLoop.TICKET_SITE_KEY)
        turn = await ToolLoop._turn(
            messages,
            tools,
            state.mode,
            conversation,
            displayer,
            user,
            None if tools else requested,
            ticket_site,
        )

        assistant = turn.output_messages[-1]
        if not assistant.tool_calls:
            await ToolLoop._keep_answer_prompt(run_context, turn, tools, state.messages, requested)
            earlier = await ToolLoop._earlier_turns(state.loop, run_context, thread_context)
            await earlier.keep(state.question, state.messages)
            # The notes are ours: kept as a user turn, the follow-up questions would be asked about them. The text
            # beside the calls stays, since an empty answer is asked for again from this prompt.
            asked = ToolLoop._tool_turns_as_text(state.messages) if tools is None else state.messages
            answer = turn.model_copy(update={"input_messages": asked})
            return await ToolLoop._finish(state, answer, exhausted, displayer, t)

        remaining = loop.tool_loop.max_tool_calls - state.tool_calls_made
        assistant = assistant.model_copy(update={"tool_calls": assistant.tool_calls[:remaining]})
        tool_set = type(agent).tool_set(state.loop)
        calls = [
            await ToolLoop._tool_event(call, state.tools, tool_set, t, run_context) for call in assistant.tool_calls
        ]
        decided = ToolCallsDecidedEvent(
            state=state.model_copy(update={"messages": [*state.messages, assistant]}),
            tool_call_ids=[call.tool_call_id for call in calls],
        )
        return [decided, *calls]

    @staticmethod
    async def _earlier_turns(loop: str, run_context: RunContext, thread_context: ThreadContext) -> EarlierToolTurns:
        return EarlierToolTurns(thread_context, loop, await run_context.get(ToolLoop.EARLIER_TURNS_SCOPE_KEY))

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.condense.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.condense.description"),
        icon="mdi:arrow-collapse-vertical",
        precondition=outgrew_the_prompt,
    )
    async def condense_step(
        agent: Agent,
        iteration: ToolLoopIterationEvent,
        conversation: ConversationFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> ToolLoopIterationEvent:
        """Condense the loop's conversation to fit the prompt again before the model decides on it."""
        condenser = ToolLoopCondenser(conversation.task_llm, conversation.input_budget, displayer, t, user)
        return ToolLoopIterationEvent(state=await condenser.condense(iteration.state))

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.gate.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.gate.description"),
        icon="mdi:shield-check-outline",
    )
    async def gate_step(
        agent: Agent,
        call: ToolEvent,
        loop: ToolLoopFields,
        run_context: RunContext,
        thread_context: ThreadContext,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> ToolCallApprovedEvent | ToolApprovalRequestEvent | ToolResultEvent | None:
        """Let the call through, or ask the user first when the tool's approval policy says so.

        The request is kept in the run's context, since the answer only names it. While the run is asking another
        approval, the request waits its turn and nothing is published yet."""
        tool_set = type(agent).tool_set_offering(call.name)
        # Only an offered tool carries its schema; a disabled, toggled-off or other set's tool must not run.
        if call.json_schema is None or not await ToolAvailability.allows(
            call.name or "", tool_set, loop.tool_loop, run_context, type(agent)
        ):
            return ToolLoop._unavailable(call.tool_call_id, call.name or "", t)
        options = await tool_set.options_in_run(call.name, run_context)
        family = tool_set.family_of(call.name)
        cite_sources = await run_context.get(CITE_SOURCES_KEY, True)
        arguments = call.parameters or {}
        if await ToolApprovals.needs_approval(
            call.name, options, loop.tool_loop, run_context, thread_context, user, family
        ):
            if await ToolApprovals.nobody_to_ask(run_context):
                return ToolResultEvent(
                    tool_call_id=call.tool_call_id,
                    name=call.name,
                    content=t("agent.tool_loop.prompt.needs_approval", tool=call.name),
                    is_error=True,
                )
            request = await ToolApprovalPrompt.request(
                type(agent), call, tool_set, options, loop.tool_loop, run_context, t, family, cite_sources
            )
            await PendingToolApprovals.queue(request, run_context)
            return await PendingToolApprovals.next_to_ask(run_context)
        return ToolCallApprovedEvent(
            tool_call_id=call.tool_call_id,
            name=call.name,
            arguments=arguments,
            kind=tool_set.kind(call.name),
            cite_sources=cite_sources,
            approved_by=ToolApprovals.remembered_approver(call.name, options, loop.tool_loop, user, family),
        )

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.approval.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.approval.description"),
        icon="mage:user-check",
    )
    async def approval_step(
        agent: Agent,
        answer: ToolApprovalResponseEvent,
        loop: ToolLoopFields,
        run_context: RunContext,
        thread_context: ThreadContext,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> (
        ToolCallApprovedEvent
        | ToolResultEvent
        | list[ToolCallApprovedEvent | ToolResultEvent | ToolApprovalRequestEvent]
        | None
    ):
        """Run an approved call, remembering the approval as the policy allows; tell the model about a declined one.

        Only a request this run is still waiting on is answered, as it was stored, and only by the run's user. The
        copy the client sends back merely names it. The tool is checked again, since the profile governs what runs,
        not the answer. Anything else is dropped without an event. An answer lets the next waiting request be asked."""
        if user is not None and answer.responded_by != user.id:
            logger.warning("[tool-loop] Dropped an approval not given by the run's user")
            return None
        request = await PendingToolApprovals.take(answer.request_event.event_id, run_context)
        if request is None:
            logger.warning("[tool-loop] Dropped an approval for a request the run is not waiting on")
            return None
        settled = await ToolLoop._settle(agent, answer, request, loop, run_context, thread_context, t, user)
        await PendingToolApprovals.release(request.event_id, run_context)
        following = await ToolLoop._ask_next(agent, loop, run_context, thread_context, t, user)
        return [settled, *following] if following else settled

    @staticmethod
    async def _settle(
        agent: Agent,
        answer: ToolApprovalResponseEvent,
        request: ToolApprovalRequestEvent,
        loop: ToolLoopFields,
        run_context: RunContext,
        thread_context: ThreadContext,
        t: LocaleHandler,
        user: UserIdentity | None,
    ) -> ToolCallApprovedEvent | ToolResultEvent:
        if not answer.response:
            await run_context.set(DECLINED_KEY.format(tool=request.name), True)
            return ToolLoop._declined(request.tool_call_id, request.name, t)
        tool_set = type(agent).tool_set_offering(request.name)
        if not await ToolAvailability.allows(request.name, tool_set, loop.tool_loop, run_context, type(agent)):
            return ToolLoop._unavailable(request.tool_call_id, request.name, t)
        if answer.remember and any(choice.remember for choice in request.choices):
            options = await tool_set.options_in_run(request.name, run_context)
            await ToolApprovals.remember(
                request.name,
                options,
                loop.tool_loop,
                run_context,
                thread_context,
                user,
                tool_set.family_of(request.name),
            )
            await ToolApprovalCoverage.remember(
                type(agent), tool_set, request.name, options, loop.tool_loop, run_context, thread_context, user
            )
        return ToolCallApprovedEvent(
            tool_call_id=request.tool_call_id,
            name=request.name,
            arguments=request.arguments,
            kind=tool_set.kind(request.name),
            cite_sources=request.cite_sources,
            approved_by=answer.responded_by,
        )

    @staticmethod
    async def _ask_next(
        agent: Agent,
        loop: ToolLoopFields,
        run_context: RunContext,
        thread_context: ThreadContext,
        t: LocaleHandler,
        user: UserIdentity | None,
    ) -> list[ToolCallApprovedEvent | ToolResultEvent | ToolApprovalRequestEvent]:
        """The next waiting request, asked now. Each is checked again first: a call to a tool the user declined in this
        run is declined without asking, as that tool is withdrawn; one the answer just before it approved for the rest
        of the run or conversation runs without asking; either way the next one in line is looked at."""
        events: list[ToolCallApprovedEvent | ToolResultEvent | ToolApprovalRequestEvent] = []
        while (request := await PendingToolApprovals.next_to_ask(run_context)) is not None:
            tool_set = type(agent).tool_set_offering(request.name)
            if await run_context.get(DECLINED_KEY.format(tool=request.name), False):
                events.append(ToolLoop._declined(request.tool_call_id, request.name, t))
            elif not await ToolAvailability.allows(request.name, tool_set, loop.tool_loop, run_context, type(agent)):
                events.append(ToolLoop._unavailable(request.tool_call_id, request.name, t))
            else:
                options = await tool_set.options_in_run(request.name, run_context)
                family = tool_set.family_of(request.name)
                if await ToolApprovals.needs_approval(
                    request.name, options, loop.tool_loop, run_context, thread_context, user, family
                ):
                    return [*events, request]
                events.append(
                    ToolCallApprovedEvent(
                        tool_call_id=request.tool_call_id,
                        name=request.name,
                        arguments=request.arguments,
                        kind=tool_set.kind(request.name),
                        cite_sources=request.cite_sources,
                        approved_by=ToolApprovals.remembered_approver(
                            request.name, options, loop.tool_loop, user, family
                        ),
                    )
                )
            await PendingToolApprovals.take(request.event_id, run_context)
            await PendingToolApprovals.release(request.event_id, run_context)
        return events

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.run_function.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.run_function.description"),
        icon="mage:stars-c",
        precondition=runs_in_the_loop,
    )
    async def run_function_step(
        agent: Agent,
        call: ToolCallApprovedEvent,
        request: RunToolLoopEvent,
        agent_config: AgentConfig,
        loop: ToolLoopFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        topic: AgentInstanceTopic,
        run_context: RunContext,
        user: UserIdentity | None = None,
        access: AccessChecker | None = None,
    ) -> ToolResultEvent:
        """Run a LlamaIndex tool; a failure goes back to the model as an error result rather than ending the run."""
        context = await ToolLoop._context(request, agent_config, displayer, t, user, access, topic, run_context)
        tool_set = type(agent).tool_set_offering(call.name)
        tool = tool_set.function_tools(context, loop.tool_loop).get(call.name) if tool_set else None
        if tool is None:
            return ToolLoop._unavailable(call.tool_call_id, call.name, t)
        try:
            output = await tool.acall(**call.arguments)
        except TypeError as error:
            return ToolResultEvent(
                tool_call_id=call.tool_call_id, name=call.name, content=f"Invalid arguments: {error}", is_error=True
            )
        except Exception as error:
            logger.exception("[tool-loop] Tool %s failed", call.name)
            return ToolResultEvent(
                tool_call_id=call.tool_call_id, name=call.name, content=f"Error: {error}", is_error=True
            )
        return ToolResultEvent(
            tool_call_id=call.tool_call_id,
            name=call.name,
            content=str(output.content),
            is_error=bool(getattr(output, "is_error", False)),
        )

    @staticmethod
    def _gathered(state: ToolLoopState, answered: list[ToolResultEvent]) -> list[ChatMessage]:
        """The context a gathering loop hands its blueprint. An answering loop never reads it, and every iteration
        event carries it, so it is only kept where it is used rather than doubling each result on the wire."""
        if state.mode != ToolLoopMode.GATHER or not state.hands_back_results:
            return state.gathered
        return [
            *state.gathered,
            *(
                message
                for result in answered
                if not result.is_error
                for message in (
                    result.block or [ChatMessage(role=MessageRole.SYSTEM, content=f"{result.name}: {result.content}")]
                )
            ),
        ]

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.join.name"),
        description=AgentLocaleString.from_i18n_path("agent.tool_loop.steps.join.description"),
        icon="mdi:call-merge",
        precondition=every_call_answered,
    )
    async def join_step(
        agent: Agent,
        decided: ToolCallsDecidedEvent,
        results: list[ToolResultEvent],
        loop: ToolLoopFields,
        conversation: ConversationFields,
        run_context: RunContext,
    ) -> ToolLoopIterationEvent:
        """Hand every result of the iteration back to the model, each within the profile's cap and all within one event,
        and what the user changed about the request while a call asked them; a conversation that outgrew the prompt is
        condensed before the model decides again."""
        by_id = {result.tool_call_id: result for result in results}
        answered = [by_id[tool_call_id] for tool_call_id in decided.tool_call_ids]
        state = decided.state
        room = loop.tool_loop.max_result_tokens
        counter = conversation.llm.token_counter
        tool_messages = [
            Message(
                role="tool",
                tool_call_id=result.tool_call_id,
                name=result.name,
                contents=[TextContent(text=ToolLoop._cut(result.content, room, counter))],
            )
            for result in answered
        ]
        noted = await RequestChanges.noted(run_context)
        answers = [noted[call_id] for call_id in decided.tool_call_ids if call_id in noted]
        changes = [answer.text for answer in answers if answer.text]
        messages = state.messages
        if answers:
            # The thinking so far is about the request before the user's reply, and Kimi trusted it over the reply.
            messages = [message.model_copy(update={"reasoning_content": None}) for message in messages]
        messages = [*RequestChanges.into(messages, changes), *tool_messages]
        joined = state.model_copy(
            update={
                "messages": messages,
                "iteration": state.iteration + 1,
                "tool_calls_made": state.tool_calls_made + len(answered),
                "gathered": ToolLoop._gathered(state, answered),
            }
        )
        outgrown = ToolLoopCondenser.outgrown(messages, state.tools, conversation.input_budget, counter)
        needs_condensing = outgrown or ToolLoopCondenser.oversized(joined)
        joined = joined.model_copy(update={"needs_condensing": needs_condensing})
        return ToolLoopIterationEvent(state=ToolLoopCondenser.within_an_event(joined))

    @staticmethod
    async def _offered(
        agent: Agent, request: RunToolLoopEvent, loop: ToolLoopFields, context: ToolContext, run_context: RunContext
    ) -> tuple[list[ToolDefinition], WithheldTools]:
        """The set's tools, less those the profile disables, the call excludes or whose toggle is off.

        The ones the profile or a toggle withholds are reported, so the model can name what is missing; the call's
        own narrowing is the blueprint's choice and stays unmentioned."""
        blueprint = type(agent)
        tool_set = blueprint.tool_set(request.loop)
        requested = [name for name in tool_set.names() if request.tools is None or name in request.tools]
        withheld = WithheldTools()
        for name in requested:
            if loop.tool_loop.is_disabled(name):
                withheld.add_by_profile(tool_set.options(name).label_in(name, context.t.locale))
        nobody_to_ask = await ToolApprovals.nobody_to_ask(run_context)
        offered = []
        for name, definition in (await tool_set.definitions(context, loop.tool_loop)).items():
            if tool_set.family_of(name) not in requested:
                continue
            if nobody_to_ask and await ToolLoop._ever_asks(name, tool_set, loop.tool_loop, run_context):
                continue
            options = tool_set.options(tool_set.family_of(name))
            if options.chat_feature and not await RequestedFeatures.contains(
                options.chat_feature, run_context, blueprint
            ):
                withheld.add_by_toggle(options.chat_feature)
                continue
            offered.append(definition)
        for name in [name for name in context.unreachable_tools if name in requested]:
            withheld.add_unreachable(tool_set.options(name).label_in(name, context.t.locale))
        return offered, withheld

    @staticmethod
    async def _ever_asks(name: str, tool_set: ToolSet, config: ToolLoopConfig, run_context: RunContext) -> bool:
        options = await tool_set.options_in_run(name, run_context)
        return ToolApprovals.ever_asks(name, options, config, tool_set.family_of(name))

    @staticmethod
    def _declined(tool_call_id: str, name: str, t: LocaleHandler) -> ToolResultEvent:
        return ToolResultEvent(
            tool_call_id=tool_call_id,
            name=name,
            content=t("agent.tool_loop.prompt.declined", tool=name),
            is_error=True,
        )

    @staticmethod
    def _unavailable(tool_call_id: str, name: str, t: LocaleHandler) -> ToolResultEvent:
        return ToolResultEvent(
            tool_call_id=tool_call_id,
            name=name,
            content=t("agent.tool_loop.prompt.unknown_tool", tool=name),
            is_error=True,
        )

    @staticmethod
    async def _context(
        request: RunToolLoopEvent,
        agent_config: AgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None,
        access: AccessChecker | None,
        topic: AgentInstanceTopic | None,
        run_context: RunContext,
    ) -> ToolContext:
        return ToolContext(
            agent_config=agent_config,
            displayer=displayer,
            t=t,
            user=user,
            access=access,
            user_text=await UserText.in_run(request.history, run_context),
            files=request.files,
            knowledge_references=request.knowledge_references,
            web_references=request.web_references,
            cite_sources=request.cite_sources,
            topic=topic,
            run_context=run_context,
        )

    @staticmethod
    async def _finish(
        state: ToolLoopState, turn: LLMEvent, exhausted: bool, displayer: EventDisplayer, t: LocaleHandler
    ) -> ToolLoopFinishedEvent:
        """The model is done. Stopping at the limits is always said in the same words, as a notice beside the answer."""
        if state.mode == ToolLoopMode.GATHER:
            await ToolLoop._status(displayer, state, t, "gathered", done=True)
            return ToolLoopFinishedEvent(loop=state.loop, block=state.gathered, stopped_early=exhausted)
        if exhausted:
            await displayer.display_notice(NoticeKind.STOPPED_EARLY, t("agent.tool_loop.notice.stopped_early"))
        return ToolLoopFinishedEvent(loop=state.loop, answer=turn, stopped_early=exhausted)

    @staticmethod
    async def _status(
        displayer: EventDisplayer, state: ToolLoopState, t: LocaleHandler, phase: str, done: bool
    ) -> None:
        await displayer.display_event(
            ToolLoopStatusEvent(loop=state.loop, description=t(f"agent.tool_loop.status.{phase}"), done=done)
        )

    @staticmethod
    def _notes(offers_tools: bool, exhausted: bool, unseen: str, t: LocaleHandler) -> list[str]:
        """What the model has to know for this turn only, so it never joins the loop's conversation. Without the first,
        a model told by its instructions to use tools calls one anyway, and the gateway strips the call to nothing."""
        notes: list[str] = []
        if not offers_tools:
            note = "limit_reached" if exhausted else "no_tools"
            notes.append(t(f"agent.tool_loop.prompt.{note}"))
        if unseen:
            notes.append(t("agent.tool_loop.prompt.unseen_text", text=unseen))
        return notes

    @staticmethod
    def _without_unseen_text(messages: list[Message]) -> tuple[list[Message], str]:
        """The messages without what the model wrote beside its tool calls since the user's question, and that text.

        Clients fold such text into a thought, and the run's answer does not hold it. A model that finds its answer in
        its own turn takes it as said, even when told otherwise, and ends with a closing line or with nothing at all.
        """
        question = max((index for index, message in enumerate(messages) if message.role == "user"), default=-1)
        kept = list(messages[: question + 1])
        unseen: list[str] = []
        for message in messages[question + 1 :]:
            beside_a_call = message.tool_calls and message.content.strip()
            unseen.extend([message.content.strip()] if beside_a_call else [])
            kept.append(message.model_copy(update={"contents": []}) if beside_a_call else message)
        return kept, "\n\n".join(unseen)

    @staticmethod
    async def written_answer(
        blueprint: type[Agent],
        finished: ToolLoopFinishedEvent,
        run_context: RunContext,
        conversation: ConversationFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> LLMEvent:
        """The loop's answer, asked for once more when it has no text.

        Kimi K2.6 now and then ends its turn with nothing right after attaching its result files, and the user got
        the files without a word about them. JSON has its own correction (`StructuredAnswer`). An answer
        that reached the output limit without text spent it on thinking, which is off the second time. The answer goes
        on with the prompt it was first asked with, since the second one words the reminder as the user's."""
        answer = finished.answer
        if ToolLoop._has_text(answer) or await RequestedResponseSchema.of(run_context, blueprint):
            return answer
        answer = await ToolLoop.ask_again(answer, conversation, displayer, t, user)
        if not ToolLoop._has_text(answer):
            raise EmptyAnswerError(f"{answer.chat_model_name} stopped ({answer.finish_reason}) twice without text.")
        return answer.model_copy(update={"input_messages": finished.answer.input_messages})

    @staticmethod
    def _has_text(answer: LLMEvent) -> bool:
        return bool(answer.output_messages and (answer.output_messages[-1].content or "").strip())

    @staticmethod
    async def ask_again(
        answer: LLMEvent,
        conversation: ConversationFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
        ticket_site: str | None = None,
    ) -> LLMEvent:
        """Ask once more for an answer that came back empty, from the same prompt and without tools.

        Thinking is off, since Kimi K2.6 now and then leaves its whole answer in the thinking, and with the reminder
        alone it did so even more often."""
        logger.warning("%s answered without text and is asked once more.", answer.chat_model_name)
        seen, unseen = ToolLoop._without_unseen_text(answer.input_messages or [])
        history = ToolLoop._tool_turns_as_text(seen)
        notes = [*ToolLoop._notes(True, False, unseen, t), t("agent.tool_loop.prompt.empty_answer")]
        reminder = Message.from_string(role="user", content="\n\n".join(notes))
        messages = [message.to_llama_index() for message in [*history, reminder]]
        async with conversation.llm.cost_reporting_llm(displayer, user=user) as llm:
            ReasoningFreeChat.switch_off(llm)
            return await displayer.display_llm_stream(conversation.llm, llm, messages, ticket_site=ticket_site)

    @staticmethod
    def _tool_turns_as_text(messages: list[Message]) -> list[Message]:
        """The loop's calls and results as one plain assistant turn, for an answer offered no tools.

        Offered no tools after a tool-call history, Gemma answers with nothing at all; in plain text it answers.
        """
        kept: list[Message] = []
        notes: list[str] = []
        for message in messages:
            if message.role == "tool":
                notes.append(f"{message.name}:\n{message.content}")
            elif message.tool_calls:
                notes.extend([message.content] if message.content else [])
            else:
                kept.extend([Message.from_string(role="assistant", content="\n\n".join(notes))] if notes else [])
                notes = []
                kept.append(message)
        kept.extend([Message.from_string(role="assistant", content="\n\n".join(notes))] if notes else [])
        return kept

    @staticmethod
    def _exhausted(state: ToolLoopState, loop: ToolLoopFields) -> bool:
        max_iterations = min(loop.tool_loop.max_iterations, state.max_iterations or loop.tool_loop.max_iterations)
        return state.iteration >= max_iterations or state.tool_calls_made >= loop.tool_loop.max_tool_calls

    @staticmethod
    async def _keep_answer_prompt(
        run_context: RunContext,
        turn: LLMEvent,
        tools: list[dict] | None,
        loop_messages: list[Message],
        requested: ResponseSchema | None,
    ) -> None:
        """Keep the prompt behind the answer for its structured correction, with the tool calls as text: the shape
        an answer offered no tools is asked in, and one a provider accepts without the tool definitions."""
        kept = (
            turn
            if tools is None
            else turn.model_copy(update={"input_messages": ToolLoop._tool_turns_as_text(loop_messages)})
        )
        await StructuredAnswer.keep_prompt(run_context, kept, requested)

    @staticmethod
    async def _turn(
        messages: list[ChatMessage],
        tools: list[dict] | None,
        mode: ToolLoopMode,
        conversation: ConversationFields,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        response_schema: ResponseSchema | None = None,
        ticket_site: str | None = None,
    ) -> LLMEvent:
        """The model's turn: streamed when it may be the reply, silent when the loop only gathers."""
        async with conversation.llm.cost_reporting_llm(displayer, user=user) as llm:
            if mode == ToolLoopMode.ANSWER:
                return await displayer.display_llm_stream(
                    conversation.llm,
                    llm,
                    messages,
                    tools=tools,
                    response_schema=response_schema,
                    ticket_site=ticket_site,
                )
            response = await (llm.achat(messages, tools=tools) if tools else llm.achat(messages))
        return LLMEvent(
            input_messages=[Message.from_llama_index(message) for message in messages],
            output_messages=[Message.from_llama_index(response.message)],
            chat_model_name=conversation.llm.model_name,
        )

    @staticmethod
    async def _tool_event(
        tool_call: dict, offered: list[ToolDefinition], tool_set: ToolSet, t: LocaleHandler, run_context: RunContext
    ) -> ToolEvent:
        function = tool_call["function"]
        raw_arguments = function.get("arguments") or {}
        try:
            arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
        except json.JSONDecodeError:
            arguments = {}
        name = function["name"]
        definition = next((tool for tool in offered if tool.name == name), None)
        options = await tool_set.options_in_run(name, run_context) if tool_set.kind(name) else ToolOptions()
        parameters = arguments if isinstance(arguments, dict) else {}
        return ToolEvent(
            tool_call_id=tool_call["id"],
            name=name,
            label=options.label_in(name, t.locale) if tool_set.kind(name) else name,
            description=definition.description if definition else None,
            json_schema=definition.parameters if definition else None,
            parameters=parameters,
            purpose=ToolCallPurpose.for_status(parameters, options, t),
        )

    @staticmethod
    def _cut(content: str, room: int, counter) -> str:
        tokens = len(counter(content))
        if tokens <= room:
            return content
        return content[: max(int(len(content) * room / tokens), 0)] + "\n[…cut to fit the context]"
