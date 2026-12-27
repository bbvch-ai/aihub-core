from datetime import date
from typing import ClassVar

from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import LLMStopEvent, RefusalStopEvent, StopEvent, UserMessageEvent
from swiss_ai_hub.core.generative_ai import limit_chat_history
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraError, JiraTicketSearch

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_reply import JiraAgentReply
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_notices import JiraNotices
from swiss_ai_hub.agent.agents.jira_agent.jira_query_prompt import JiraQueryPrompt
from swiss_ai_hub.agent.agents.jira_agent.jira_query_writer import JiraQueryWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.capabilities.conversation.structured_answer import StructuredAnswer
from swiss_ai_hub.agent.capabilities.requested_response_schema import RequestedResponseSchema
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.step import step

_KEY = "agent.jira_agent"
# Holds a model's thinking too: at 1,024 GLM 5.3 Flash used it up before writing the condition, at 4,096 rarely.
QUERY_MAX_TOKENS = 4096


class JiraAgent(Agent):
    """Answers a request from the live Jira tickets it selects, as the profile's instructions say.

    Each turn the model writes a JQL condition from the request, Jira validates it alone and within the permitted
    projects and the fixed filter, every matching ticket is read, and the answer streams. A selection that does not
    fit is refused with what to narrow, never clipped. Every turn without an answer ends as a `RefusalStopEvent`
    whose reason a calling agent or flow can act on. There is no meta-question check: every message is a request
    for tickets, as the agent is mostly called by other agents and flows.
    """

    name: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(f"{_KEY}.metadata.name")
    description: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(f"{_KEY}.metadata.description")
    icon: ClassVar[str] = "mdi:jira"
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
                llm.max_tokens = QUERY_MAX_TOKENS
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
            searched = JiraUnknownValue.searched_words(query.condition)
            restricted = JiraUnknownValue.restricts_beyond_text(query.condition)
            no_matches = JiraErrorReply.no_matches(config.mandatory_filter, config.projects(), t, searched, restricted)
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
