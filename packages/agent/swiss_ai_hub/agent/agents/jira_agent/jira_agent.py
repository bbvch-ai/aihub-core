import logging
from datetime import date
from typing import ClassVar

from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    LLMStopEvent,
    RefusalStopEvent,
    StopEvent,
    ToolLoopIterationEvent,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import limit_chat_history
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraError, JiraTicketSearch

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_reply import JiraAgentReply
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_mode import JiraAnswerMode
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_ending import JiraLoopEnding
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_prompt import JiraLoopPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_notices import JiraNotices
from swiss_ai_hub.agent.agents.jira_agent.jira_own_tickets import JiraOwnTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_query_prompt import JiraQueryPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_short_answer import JiraShortAnswer
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_reports import JiraSprintReports
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes
from swiss_ai_hub.agent.agents.jira_agent.jira_tools import JiraTools
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.capabilities.conversation.structured_answer import StructuredAnswer
from swiss_ai_hub.agent.capabilities.requested_response_schema import RequestedResponseSchema
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.precondition import precondition
from swiss_ai_hub.agent.workflow.decorators.step import step

logger = logging.getLogger(__name__)
_KEY = "agent.jira_agent"


@precondition()
async def reads_all_tickets_at_once(config: JiraAgentConfig) -> bool:
    return config.answer_mode != JiraAnswerMode.STEP_BY_STEP


@precondition()
async def answers_step_by_step(config: JiraAgentConfig) -> bool:
    return config.answer_mode == JiraAnswerMode.STEP_BY_STEP


class JiraAgent(Agent):
    """Answers a request from the live Jira tickets it selects, as the profile's instructions say.

    A profile picks one of two ways (`JiraAnswerMode`):

    - **All tickets at once**, the default. Each turn the model writes a JQL condition from the request, Jira validates
      it alone and within the permitted projects and the fixed filter, every matching ticket is read, and the answer
      streams. A selection that does not fit is refused with what to narrow, never clipped.
    - **Step by step.** The model answers with three read-only tools that find, count and read tickets within the same
      projects and filter, so it reads only what the question needs, and code counts every number.

    Every turn without an answer ends as a `RefusalStopEvent` whose reason a calling agent or flow can act on. There is
    no meta-question check: every message is a request for tickets, as the agent is mostly called by other agents and
    flows.
    """

    name: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(f"{_KEY}.metadata.name")
    description: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(f"{_KEY}.metadata.description")
    icon: ClassVar[str] = "mdi:jira"
    tools = ToolLoop.over(JiraTools)
    completion_stops: ClassVar[tuple[type[StopEvent], ...]] = (LLMStopEvent, RefusalStopEvent)

    @step(
        name=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.contextualize.name"),
        description=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.contextualize.description"),
        icon="mage:edit",
    )
    async def contextualize_step(
        self, event: UserMessageEvent, config: JiraAgentConfig
    ) -> Conversation.ContextualizeRequest:
        """The message is not handed over, so it is not inspected for a meta question: "What changed in 2.0?" is a
        question about tickets, and a caller sending one expects tickets."""
        history = limit_chat_history(chat_history=event.messages, number_of_input_tokens=config.input_budget)
        return Conversation.contextualize(history=history)

    @step(
        name=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.write_query.name"),
        description=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.write_query.description"),
        icon="mdi:database-search-outline",
        precondition=reads_all_tickets_at_once,
    )
    async def write_query_step(
        self,
        ctx: Conversation.Contextualized,
        config: JiraAgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> JiraQueryWrittenEvent | Conversation.CompleteRequest:
        """One Jira session for the versions and every check, so a correction asks Jira only about what changed."""
        request = ctx.history[-1].content or ""
        earlier = JiraQueryPrompt.earlier_requests(ctx.history, config.llm.token_counter)
        try:
            async with (
                JiraTicketSearch.session(config.jira, config.projects()) as session,
                config.llm.cost_reporting_llm(displayer, user=user) as llm,
            ):
                JiraShortAnswer.limit(llm)
                written = await JiraQueryWriter(session, config, llm, displayer, t).write(
                    request, earlier, date.today()
                )
        except JiraError as failure:
            written = JiraErrorReply.from_error(failure, t)
        if isinstance(written, JiraErrorReply):
            return await JiraAgentReply.refuse(written, ctx.history, displayer, JiraAgent.__name__, t)
        return written

    @step(
        name=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.answer.name"),
        description=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.answer.description"),
        icon="mage:message",
    )
    async def answer_step(
        self,
        query: JiraQueryWrittenEvent,
        ctx: Conversation.Contextualized,
        config: JiraAgentConfig,
        run_context: RunContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> Conversation.CompleteRequest:
        """The tickets are read again here rather than carried on an event, in a session of its own: the step may
        run on another replica, and the condition is checked again before anything is searched. A refusal about how
        many tickets the query selected says how it read the request too, as an answer would."""
        speaker = JiraAgent.__name__
        try:
            async with JiraTicketSearch.session(config.capped_jira(), config.projects()) as session:
                tickets = await session.tickets([config.mandatory_filter, query.condition])
        except JiraError as failure:
            refusal = JiraErrorReply.from_error(failure, t).with_notes(query.notes)
            return await JiraAgentReply.refuse(refusal, ctx.history, displayer, speaker, t)
        if not tickets:
            no_matches = JiraErrorReply.no_matches(config.mandatory_filter, config.projects(), t)
            return await JiraAgentReply.refuse(no_matches.with_notes(query.notes), ctx.history, displayer, speaker, t)
        await displayer.display_thought(t(f"{_KEY}.thoughts.tickets_found", count=len(tickets)))
        writer = JiraAnswerWriter(config, displayer, t)
        prompt = writer.prompt(query.condition, tickets, ctx.history, query.notes)
        if isinstance(prompt, JiraErrorReply):
            return await JiraAgentReply.refuse(prompt.with_notes(query.notes), ctx.history, displayer, speaker, t)
        response_schema = await RequestedResponseSchema.of(run_context, type(self))
        async with config.llm.cost_reporting_llm(displayer, user=user) as llm:
            answer = await writer.stream(llm, prompt, response_schema)
        if isinstance(answer, JiraErrorReply):
            refusal = answer.with_notes(query.notes)
            return await JiraAgentReply.refuse(refusal, ctx.history, displayer, speaker, t, after_streamed_text=True)
        notes = await JiraNotices.answer(
            answer, ctx.history[-1].content or "", query.notes, displayer, t, json_answer=response_schema is not None
        )
        await StructuredAnswer.keep_prompt(run_context, answer, response_schema)
        return JiraAgentReply.answered(answer, notes)

    @step(
        name=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.start_loop.name"),
        description=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.start_loop.description"),
        icon="mdi:toolbox-outline",
        precondition=answers_step_by_step,
    )
    async def start_loop_step(
        self,
        ctx: Conversation.Contextualized,
        config: JiraAgentConfig,
        run_context: RunContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> ToolLoop.RunRequest | Conversation.CompleteRequest:
        """What must be known before the model decides anything: whether Jira can be read at all, the releases, the JQL
        the user typed, and whether they ask about "my tickets", which nobody can tell here."""
        try:
            async with JiraTicketSearch.session(config.jira, config.projects()) as session:
                versions = await session.versions()
                question = await JiraLoopQuestion.of(ctx.history, session, versions)
                projects = session.project_details
                extra = await JiraExtraFields.read(
                    config.additional_field_names(), session, JiraFieldName.every_name(), t
                )
                profile = await JiraProfileFilter.read(config.mandatory_filter, session)
                site = session.site
                boundary = config.boundary_fingerprint(session.account_id)
        except JiraError as failure:
            refusal = JiraErrorReply.from_error(failure, t)
            return await JiraAgentReply.refuse(refusal, ctx.history, displayer, JiraAgent.__name__, t)
        refusal = await JiraOwnTickets.refusal(ctx.history, config.llm, displayer, user, t)
        if refusal is not None:
            return await JiraAgentReply.refuse(refusal, ctx.history, displayer, JiraAgent.__name__, t)
        as_json = await RequestedResponseSchema.of(run_context, type(self)) is not None
        await extra.keep(run_context)
        await profile.keep(run_context)
        await question.keep(run_context)
        await run_context.set(ToolLoop.PLACEHOLDERS_KEY, question.typed.texts_to_put_back(as_json))
        await run_context.set(ToolLoop.TICKET_SITE_KEY, site)
        await run_context.set(ToolLoop.EARLIER_TURNS_SCOPE_KEY, boundary)
        prompt = JiraLoopPrompt.message(
            projects,
            versions,
            question.today,
            config.response_instructions,
            config.query_instructions,
            extra.for_loop,
            sprint_report=JiraSprintReports.are_asked_for(question.messages[0]),
        )
        return JiraAgent.tools.run([prompt, *question.conversation(ctx.history)], cite_sources=False)

    @step(
        name=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.complete_loop.name"),
        description=AgentLocaleString.from_i18n_path(f"{_KEY}.steps.complete_loop.description"),
        icon="mage:message",
        max_executions_per_run=1,
    )
    async def complete_loop_step(
        self,
        finished: ToolLoop.Finished,
        ctx: Conversation.Contextualized,
        config: JiraAgentConfig,
        run_context: RunContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
        results: list[ToolResultEvent] | None = None,
        iterations: list[ToolLoopIterationEvent] | None = None,
    ) -> Conversation.CompleteRequest:
        """The answer has streamed already; what its tool calls came to decides how the turn ends."""
        question = await JiraLoopQuestion.load(run_context)
        outcomes = await JiraToolOutcomes.load(run_context, results or [])
        first = min(iterations or [], key=lambda iteration: iteration.state.iteration, default=None)
        response_schema = await RequestedResponseSchema.of(run_context, type(self))
        profile = await JiraProfileFilter.load(run_context)
        ending = JiraLoopEnding(config, question, outcomes, profile, displayer, t)
        ending.log_numbers_without_source(finished.answer.output_messages[-1].content or "", results or [], first)
        if response_schema is not None:
            await question.show_typed_jql_in_kept_prompt(run_context)
        restored = first is not None and any(message.role == "tool" for message in first.state.messages)
        return await ending.end(finished, ctx.history, response_schema, restored)
