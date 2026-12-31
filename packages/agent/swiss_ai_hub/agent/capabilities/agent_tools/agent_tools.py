import json
import logging
from http import HTTPStatus
from typing import Any, ClassVar

from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events import BaseEvent
from swiss_ai_hub.core.events.agent import (
    AgentInTheLoop,
    AgentInTheLoopRequestEvent,
    ControlEvent,
    LLMEvent,
    LLMStopEvent,
    RefusalStopEvent,
    StopEvent,
    ToolCallApprovedEvent,
    ToolDefinition,
    ToolResultEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.requester import RequestFailedError

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_arguments import AgentToolArguments
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_fields import AgentToolFields
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_offer import AgentToolOffer
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_start import AgentToolStart
from swiss_ai_hub.agent.capabilities.agent_tools.handed_back_tables import HandedBackTables
from swiss_ai_hub.agent.capabilities.agent_tools.offered_agents import OfferedAgents
from swiss_ai_hub.agent.capabilities.agent_tools.pending_agent_call import PendingAgentCall
from swiss_ai_hub.agent.capabilities.agent_tools.pending_agent_calls import PendingAgentCalls
from swiss_ai_hub.agent.capabilities.capability import Capability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.precondition import precondition
from swiss_ai_hub.agent.workflow.decorators.step import step

logger = logging.getLogger(__name__)

ASK_AGENT_TOOL = "ask_agent"
DESCRIPTION_LIMIT = 1024
DELEGATED_BY_KEY = "delegated_by"


@precondition()
async def asks_an_agent(call: ToolCallApprovedEvent) -> bool:
    """Every name the family owns, so no call it owns goes unanswered: one it never offered is told so by the step."""
    return AgentTools.owns_tool(call.name)


@precondition()
async def answers_an_agent_call(
    outcome: AgentInTheLoop.response | AgentInTheLoop.exception | AgentInTheLoop.timeout, run_context: RunContext
) -> bool:
    return await PendingAgentCalls.find(outcome.request_event_id, run_context) is not None


class AgentTools(Capability):
    """
    Other agents the asking user may use, each offered to the model as a tool of its own
    (`ask_agent__{profile}_{hash}`, see `OfferedAgents._tool_name`).

    The model calls one with a self-contained request; the agent runs with the asking user on a thread and display of
    its own through `AgentInTheLoop`, so its answer reaches the model as the tool result and only its steps reach the
    user, under the tool call. An agent that fails or misses the profile's deadline answers with an error, and the run
    continues. Which agents are offered is decided once per run (`OfferedAgents`): online, conversational, permitted
    to the asking user, admitted by the profile, never the asking agent itself, and none at the end of a chain of
    `max_depth` delegations.
    """

    calls: ClassVar[dict[type[ControlEvent], tuple[type[ControlEvent], ...]]] = {}
    tool_name: ClassVar[str] = ASK_AGENT_TOOL
    tool_family: ClassVar[bool] = True
    tool_config: ClassVar[type[AgentToolFields]] = AgentToolFields
    tool_options: ClassVar[ToolOptions] = ToolOptions(
        label=AgentLocaleString.from_i18n_path("agent.agent_tools.tool.label")
    )

    @classmethod
    async def tool_definitions(cls, context: ToolContext) -> list[ToolDefinition]:
        config = getattr(context.agent_config, "agent_tools", None)
        if (
            config is None
            or context.access is None
            or context.callable_agents is None
            or context.run_context is None
            or await AgentTools._at_the_depth_limit(context.run_context, config.max_depth)
        ):
            return []
        try:
            online = await context.callable_agents.online_agents()
        except (TimeoutError, RequestFailedError):
            # Asked on every message: an API that is down costs this turn its agent tools, not the whole answer.
            context.unreachable_tools.append(ASK_AGENT_TOOL)
            logger.warning("[agent-tools] The API did not list the callable agents; offering none")
            return []
        chosen = OfferedAgents.choose(online, config, context.access, context.topic, ASK_AGENT_TOOL)
        await OfferedAgents.keep([offer.offered for offer in chosen], context.run_context)
        return [
            ToolDefinition(
                name=offer.offered.tool_name,
                description=AgentTools._description(offer, context.t),
                parameters=offer.offered.input_schema or AgentToolArguments.schema_for(context.t),
            )
            for offer in chosen
        ]

    @classmethod
    async def member_options(cls, name: str, run_context: RunContext) -> ToolOptions:
        offered = await OfferedAgents.find(name, run_context)
        if offered is None:
            return cls.tool_options
        kind = "approval_summary_structured" if offered.is_structured else "approval_summary"
        summary = AgentLocaleString.from_i18n_path(f"agent.agent_tools.tool.{kind}")
        return ToolOptions(
            label=offered.label,
            approval_summary=LocaleString(
                **{
                    locale: summary.in_locale(locale)
                    .replace("{agent}", offered.label.in_locale(locale))
                    .replace("{event}", offered.event_name or "")
                    for locale in LocaleString.model_fields
                }
            ),
            default_approval=offered.approval,
            list_arguments=offered.is_structured,
        )

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.agent_tools.steps.ask_as_tool.name"),
        description=AgentLocaleString.from_i18n_path("agent.agent_tools.steps.ask_as_tool.description"),
        icon="mage:robot",
        precondition=asks_an_agent,
    )
    async def ask_agent_step(
        agent: Agent,
        call: ToolCallApprovedEvent,
        tool: AgentToolFields,
        run_context: RunContext,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> AgentInTheLoopRequestEvent | ToolResultEvent:
        """The model asked an agent it was offered: start that agent's run for the asking user."""
        offered = await OfferedAgents.find(call.name, run_context)
        if offered is None or user is None or tool.agent_tools is None:
            return AgentTools._error(call, t("agent.agent_tools.result.not_offered"))
        try:
            start_event = AgentToolStart.for_call(offered, call.arguments, user, t.locale)
        except ValueError as error:
            return AgentTools._error(call, t("agent.agent_tools.result.invalid_arguments", problems=str(error)))
        request = AgentInTheLoop.invoke(
            agent_class=offered.agent_class,
            agent_id=offered.agent_id,
            start_event=start_event,
            share_thread_id=False,
            share_display_id=False,
            timeout_seconds=tool.agent_tools.timeout_seconds,
            max_timeout_seconds=tool.agent_tools.max_timeout_seconds,
            tool_call_id=call.tool_call_id,
        )
        await PendingAgentCalls.keep(
            request.event_id, PendingAgentCall(tool_call_id=call.tool_call_id, tool_name=call.name), run_context
        )
        logger.info(
            "[agent-tools] %s asks %s/%s for user %s in tenant %s",
            agent.__class__.__name__,
            offered.agent_class,
            offered.agent_id,
            user.id,
            user.acting_within_tenant.id if user.acting_within_tenant else None,
        )
        return request

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.agent_tools.steps.answer_tool_call.name"),
        description=AgentLocaleString.from_i18n_path("agent.agent_tools.steps.answer_tool_call.description"),
        icon="mage:robot",
        precondition=answers_an_agent_call,
    )
    async def agent_answered_step(
        agent: Agent,
        outcome: AgentInTheLoop.response | AgentInTheLoop.exception | AgentInTheLoop.timeout,
        run_context: RunContext,
        thread: ThreadContext,
        agent_config: AgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> ToolResultEvent | None:
        """Hand the agent's answer, failure or silence back to the model as the tool call's result; a table the agent
        handed back is taken as this run's own extraction.

        Two copies of one answer handled at once both pass the precondition; the one that finds the call already
        taken is dropped without an event, as the call has its result."""
        call = await PendingAgentCalls.take(outcome.request_event_id, run_context)
        if call is None:
            logger.warning("[agent-tools] Dropped a second answer to request %s", outcome.request_event_id)
            return None
        if outcome.is_aitl_response_event:
            stop = outcome.stop_event
            if stop.handed_back_table is not None and (
                taken := await HandedBackTables.result(
                    stop.handed_back_table,
                    call,
                    user=user,
                    agent=agent,
                    agent_config=agent_config,
                    run_context=run_context,
                    thread=thread,
                    displayer=displayer,
                    t=t,
                )
            ):
                return taken
            if answer := AgentTools._answer_of(stop, t):
                return ToolResultEvent(tool_call_id=call.tool_call_id, name=call.tool_name, content=answer)
            content = t("agent.agent_tools.result.empty")
        elif outcome.is_in_the_loop_timeout_event:
            content = await AgentTools._no_answer(outcome, call, run_context, t)
        else:
            # The callee's own error text may name hosts or internals the model would repeat to the user.
            logger.warning(
                "[agent-tools] %s failed for call %s: %s",
                call.tool_name,
                call.tool_call_id,
                outcome.exception_event.message,
            )
            unavailable = outcome.exception_event.http_status_code == HTTPStatus.SERVICE_UNAVAILABLE
            content = t(f"agent.agent_tools.result.{'unavailable' if unavailable else 'failed'}")
        return ToolResultEvent(tool_call_id=call.tool_call_id, name=call.tool_name, content=content, is_error=True)

    @staticmethod
    async def _no_answer(
        timeout: AgentInTheLoop.timeout, call: PendingAgentCall, run_context: RunContext, t: LocaleHandler
    ) -> str:
        offered = await OfferedAgents.find(call.tool_name, run_context)
        agent = offered.label.in_locale(t.locale) if offered else call.tool_name
        if timeout.max_timeout_seconds is not None:
            minutes = f"{timeout.max_timeout_seconds / 60:g}"
            return t("agent.agent_tools.result.still_working", agent=agent, minutes=minutes)
        return t("agent.agent_tools.result.no_answer", agent=agent, seconds=f"{timeout.timeout_seconds:g}")

    @staticmethod
    async def _at_the_depth_limit(run_context: RunContext, max_depth: int) -> bool:
        delegation = await run_context.get(DELEGATED_BY_KEY)
        return bool(delegation) and delegation["depth"] >= max_depth

    @staticmethod
    def _description(offer: AgentToolOffer, t: LocaleHandler) -> str:
        text = t(
            "agent.agent_tools.tool.description",
            agent=offer.offered.label.in_locale(t.locale),
            purpose=offer.description.in_locale(t.locale),
        )
        if offer.offered.is_structured:
            text += " " + t("agent.agent_tools.tool.structured", purpose=offer.purpose or offer.offered.event_name)
        return text[:DESCRIPTION_LIMIT]

    @staticmethod
    def _answer_of(stop: StopEvent, t: LocaleHandler) -> str | None:
        """The answer text, else the stop event's own fields as JSON; None when neither says anything.

        A refusal with text keeps its reason next to it, so the calling model can tell "nothing matches" from "the
        request was invalid" without reading a sentence written for a person, in whatever language."""
        if text := AgentTools._text_of(stop, t):
            if isinstance(stop, RefusalStopEvent):
                return json.dumps({"reason": stop.reason, "answer": text}, ensure_ascii=False)
            return text
        own = AgentTools._typed_result(stop)
        return json.dumps(own) if any(value is not None for value in own.values()) else None

    @staticmethod
    def _text_of(stop: StopEvent, t: LocaleHandler) -> str | None:
        """The answer, then the notes the agent showed its own user, labelled: the caller's user never saw those
        cards, and the calling model must not take them for what its user already knows. An answer in a schema stays
        its JSON alone, which the notes would break."""
        said = stop.answer_text()
        if not isinstance(stop, LLMStopEvent) or not stop.notes or stop.structured_output is not None:
            return said
        notes = t("agent.agent_tools.result.notes") + "\n" + "\n".join(stop.notes)
        return f"{said}\n\n{notes}" if said else notes

    @staticmethod
    def _typed_result(stop: StopEvent) -> dict[str, Any]:
        """
        The stop event's own fields, without the envelope every event carries, which tells the model nothing. An LLM
        run's prompt, history, model and tools are left out too: they are the callee's internals, and its system prompt
        or retrieved context must not reach a model that may repeat them to the user.
        """
        hidden = set(StopEvent.model_fields) | BaseEvent._api_server_fields
        if isinstance(stop, LLMEvent):
            hidden |= set(LLMEvent.model_fields) | {"notes"}
        dumped = stop.model_dump(mode="json")
        return {name: value for name, value in dumped.items() if name not in hidden and name[0] != "_"}

    @staticmethod
    def _error(call: ToolCallApprovedEvent, content: str) -> ToolResultEvent:
        return ToolResultEvent(tool_call_id=call.tool_call_id, name=call.name, content=content, is_error=True)
