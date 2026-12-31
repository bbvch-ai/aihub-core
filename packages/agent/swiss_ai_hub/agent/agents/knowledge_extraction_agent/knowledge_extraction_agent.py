import asyncio
from typing import ClassVar

from swiss_ai_hub.core.auth import AccessChecker, UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    ExtractRecordsEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.chat_request import ChatRequest
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.discovery_prompt import DiscoveryPrompt
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_answer import ExtractionAnswer
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_notices import ExtractionNotices
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form import ExtractionRequestForm
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form_request_event import (
    ExtractionRequestFormRequestEvent,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form_response_event import (
    ExtractionRequestFormResponseEvent,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_start import ExtractionStart
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selected_extraction import SelectedExtraction
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_call import SelectionCall
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback import SelectionFallback
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools import KnowledgeDocumentTools
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_confirmation import ExtractionConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_form import ExtractionForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answers import ExtractionRequestAnswers
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction import RecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.record_selection_tools import RecordSelectionTools
from swiss_ai_hub.agent.capabilities.record_extraction.sample_awaiting_confirmation import SampleAwaitingConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.step import step


class KnowledgeExtractionAgent(Agent):
    """Turns one chat message into one table across many knowledge documents, every row naming its file.

    One structured call reads where, which rows and which columns from the message. Where the profile asks
    (`ExtractionConfirmation`), the user confirms or corrects them in a form before any document is read; elsewhere,
    and always when another agent asks, the request is extracted as read and stated above the table. By default every
    document in the profile's collections and glob is then read, narrowed only by the folders or files the user named
    and the period the paths date, so the table cannot miss a document for its wording. With
    `knowledge_documents.discovery`, the model instead finds the documents in a bounded loop over the document tools and
    settles them with `select_knowledge_documents`. Either way the selection is resolved within the profile's glob and
    ceiling, `RecordExtraction` extracts every document in parallel (a large selection, where the profile asks, after
    the user confirmed its sample), and the table's preview is the answer, its whole as a file.
    """

    name: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(
        "agent.knowledge_extraction_agent.metadata.name"
    )
    description: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path(
        "agent.knowledge_extraction_agent.metadata.description"
    )
    icon: ClassVar[str] = "mdi:table-search"
    tools = ToolLoop.over(KnowledgeDocumentTools, RecordSelectionTools)

    @step(
        name=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.contextualize.name"),
        description=AgentLocaleString.from_i18n_path(
            "agent.knowledge_extraction_agent.steps.contextualize.description"
        ),
        icon="mage:edit",
    )
    async def contextualize_step(
        self,
        event: UserMessageEvent,
        agent_config: KnowledgeExtractionAgentConfig,
        t: LocaleHandler,
        access: AccessChecker | None = None,
    ) -> Conversation.ContextualizeRequest:
        """The instructions, naming the run's collections and glob, lead the conversation the loop works on."""
        scope = await asyncio.to_thread(
            KnowledgeDocumentScope.of, agent_config, event.knowledge_references, access, t.locale
        )
        instructions = agent_config.instructions_in(event.locale)
        history = DiscoveryPrompt.history(
            event.messages,
            scope,
            instructions,
            agent_config.input_budget,
            t,
        )
        return Conversation.contextualize(history=history, message=event)

    @step(
        name=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.discover.name"),
        description=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.discover.description"),
        icon="mdi:file-search-outline",
    )
    async def discover_step(
        self,
        ctx: Conversation.Contextualized,
        event: UserMessageEvent,
        agent_config: KnowledgeExtractionAgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        thread: ThreadContext,
        run_context: RunContext,
        access: AccessChecker | None = None,
        user: UserIdentity | None = None,
    ) -> (
        ExtractionRequestFormRequestEvent
        | ToolLoop.RunRequest
        | RecordExtraction.ExtractRequest
        | Conversation.CompleteRequest
    ):
        """Read the request and, where the profile asks, ask the user to confirm it; elsewhere extract it as read, or
        search for its documents with discovery. A "yes" to a waiting sample extracts it without a form; with no
        collection the user may read, or only `#` references outside the profile, say so instead."""
        scope = await asyncio.to_thread(
            KnowledgeDocumentScope.of, agent_config, event.knowledge_references, access, t.locale
        )
        if not scope.collections:
            notices = [
                t("agent.knowledge_extraction_agent.messages.no_collections"),
                *ExtractionNotices.for_table(scope, False, t),
            ]
            return await ExtractionAnswer.notice("\n\n".join(notices), ctx.query, displayer)
        if (unread := CollectionBoundary.reference_refusal(event.knowledge_references, scope, t)) is not None:
            return await ExtractionAnswer.notice(unread, ctx.query, displayer)
        awaiting = await SampleAwaitingConfirmation.load(thread, agent_config.agent_id)
        listing = await WholeScopeRequest.listing(scope)
        understood = await ChatRequest.reading(
            ctx.history, scope, listing, agent_config, awaiting, displayer, user, t, event.locale
        )
        if isinstance(understood, str):
            return await ExtractionAnswer.notice(understood, ctx.query, displayer)
        if isinstance(understood, ExtractRecordsEvent):
            return understood
        searches = agent_config.knowledge_documents.discovery is True
        if not await ExtractionConfirmation.asks(agent_config, run_context):
            started = await ExtractionStart.of(
                understood,
                ctx.history,
                None,
                KnowledgeExtractionAgent.tools,
                event.knowledge_references,
                scope,
                listing,
                searches,
                run_context,
                displayer,
                t,
            )
            return await ExtractionAnswer.notice(started, ctx.query, displayer) if isinstance(started, str) else started
        if (outside := CollectionBoundary.refusal(understood, scope, t)) is not None:
            return await ExtractionAnswer.notice(outside, ctx.query, displayer)
        if (refusal := TypeBoundary.refusal(understood, scope, t)) is not None:
            return await ExtractionAnswer.notice(refusal, ctx.query, displayer)
        if (conflict := ProfileBoundary.refusal(understood, t)) is not None:
            return await ExtractionAnswer.notice(conflict, ctx.query, displayer)
        places = ExtractionForm.places(listing.documents, t)
        notices = [
            *CollectionBoundary.lines(understood, scope, t),
            *WholeScopeRequest.unmatched(understood, listing, t),
        ]
        return await ExtractionRequestForm.ask(understood, places, notices, searches, run_context, t)

    @step(
        name=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.confirm_request.name"),
        description=AgentLocaleString.from_i18n_path(
            "agent.knowledge_extraction_agent.steps.confirm_request.description"
        ),
        icon="mdi:form-select",
    )
    async def confirm_request_step(
        self,
        response: ExtractionRequestFormResponseEvent,
        ctx: Conversation.Contextualized,
        event: UserMessageEvent,
        agent_config: KnowledgeExtractionAgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        run_context: RunContext,
        access: AccessChecker | None = None,
        user: UserIdentity | None = None,
    ) -> ToolLoop.RunRequest | RecordExtraction.ExtractRequest | Conversation.CompleteRequest:
        """Extract what the user confirmed: from the whole scope, or, with discovery, from the documents the model
        finds for the confirmed parts and keywords. What the user wrote in the form is read once more, with no second
        form; a typed "no" extracts nothing."""
        if ExtractionForm.is_no(response.response):
            return await ExtractionAnswer.notice(
                t("agent.knowledge_extraction_agent.messages.declined"), ctx.query, displayer
            )
        scope = await asyncio.to_thread(
            KnowledgeDocumentScope.of, agent_config, event.knowledge_references, access, t.locale
        )
        searches = agent_config.knowledge_documents.discovery is True
        understood = await ExtractionRequestForm.understood(run_context)
        answers = ExtractionRequestAnswers.of(response.response, understood, t, searches)
        reading: ExtractionRequestAnswer | None = answers.reading
        listing = await WholeScopeRequest.listing(scope)
        if answers.correction is not None:
            history = ExtractionRequestReading.with_answer(
                ctx.history, response.request_event.question, answers.correction
            )
            reread = await ChatRequest.read(
                history,
                scope,
                listing,
                agent_config,
                False,
                displayer,
                user,
                t,
                event.locale,
                widens_period_folders=answers.keeps_location,
                written_location=answers.written_location,
            )
            if isinstance(reread, str):
                return await ExtractionAnswer.notice(reread, ctx.query, displayer)
            reading = reread
        if reading is None or not reading.is_table_request:
            return await ExtractionAnswer.notice(
                t("agent.knowledge_extraction_agent.messages.no_request"), ctx.query, displayer
            )
        reading = answers.applied(reading).with_profile_columns(agent_config.record_extraction.profile_columns)
        started = await ExtractionStart.of(
            reading,
            ctx.history,
            response.request_event.question,
            KnowledgeExtractionAgent.tools,
            event.knowledge_references,
            scope,
            listing,
            searches,
            run_context,
            displayer,
            t,
        )
        return await ExtractionAnswer.notice(started, ctx.query, displayer) if isinstance(started, str) else started

    @step(
        name=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.plan.name"),
        description=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.plan.description"),
        icon="mdi:table-search",
        max_executions_per_run=1,
    )
    async def plan_step(
        self,
        finished: ToolLoop.Finished,
        ctx: Conversation.Contextualized,
        event: UserMessageEvent,
        agent_config: KnowledgeExtractionAgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        run_context: RunContext,
        decided: list[ToolCallsDecidedEvent] | None = None,
        calls: list[ToolCallApprovedEvent] | None = None,
        results: list[ToolResultEvent] | None = None,
        access: AccessChecker | None = None,
        user: UserIdentity | None = None,
    ) -> RecordExtraction.ExtractRequest | Conversation.CompleteRequest:
        """Extract from the documents the model settled on, re-resolved within the profile's limits and the places the
        user confirmed. A model that ended its search without stating a selection is asked once for the selection its
        searches point to; one stopped at its limit before it did is asked for folders and paths only, since its hits
        are incomplete. A stopped search whose own selection stands still marks the table as possibly incomplete. The
        confirmed values, document condition and row condition are what is extracted, whatever the model passed, and the
        confirmed period is applied to the dates in the paths; the confirmed exact keywords order the documents when
        the model named none, and a confirmed calculation is named under the table."""
        scope = await asyncio.to_thread(
            KnowledgeDocumentScope.of, agent_config, event.knowledge_references, access, t.locale
        )
        confirmed = await ExtractionRequestForm.confirmed(run_context)
        selection = SelectionCall.last(decided, calls, results)
        by_location = selection is None and finished.stopped_early
        if selection is None:
            lines = (
                [*ProfileBoundary.lines(confirmed, t), *ExtractionRequestParts.of(confirmed, t, True).lines(t)]
                if confirmed
                else []
            )
            selection = await SelectionFallback.ask(
                ctx.query, calls or [], results or [], scope, agent_config.llm, displayer, user, t, by_location, lines
            )
        if selection is None:
            notices = [
                ExtractionNotices.without_selection(agent_config, finished.stopped_early, t),
                *ExtractionNotices.for_table(scope, False, t),
            ]
            return await ExtractionAnswer.notice("\n\n".join(notices), ctx.query, displayer)
        if confirmed is None:
            return SelectedExtraction.of(selection, scope, finished, by_location, t)
        within = await WholeScopeRequest.within(selection.selection, confirmed.locations, scope, t)
        if isinstance(within, str):
            return await ExtractionAnswer.notice(within, ctx.query, displayer)
        as_confirmed = selection.model_copy(
            update={
                "any_of": within.any_of,
                "fields": confirmed.fields,
                "instructions": confirmed.bounded_rows(t),
                "row_terms": confirmed.row_terms,
                "document_terms": selection.document_terms or confirmed.document_terms,
            }
        )
        calculation = confirmed.calculation
        return SelectedExtraction.of(
            as_confirmed,
            scope,
            finished,
            by_location,
            t,
            calculation,
            confirmed.bounded_document_condition(t),
            confirmed.path_date_range,
            confirmed.bounded_filter,
            confirmed.record_kind,
            confirmed.bounded_kinds,
        )

    @step(
        name=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.complete.name"),
        description=AgentLocaleString.from_i18n_path("agent.knowledge_extraction_agent.steps.complete.description"),
        icon="mage:message",
    )
    async def complete_step(
        self,
        extracted: RecordExtraction.Extracted,
        ctx: Conversation.Contextualized,
        event: UserMessageEvent,
        agent_config: KnowledgeExtractionAgentConfig,
        displayer: EventDisplayer,
        t: LocaleHandler,
        run_context: RunContext,
        access: AccessChecker | None = None,
    ) -> Conversation.CompleteRequest:
        """The table is the answer: stream it with its summary, below the request as it was read, and complete the
        run."""
        reading = await ExtractionRequestForm.confirmed(run_context)
        understood = None
        if reading is not None:
            scope = await asyncio.to_thread(
                KnowledgeDocumentScope.of, agent_config, event.knowledge_references, access, t.locale
            )
            searches = agent_config.knowledge_documents.discovery is True
            understood = UnderstoodRequest.text(
                reading, scope, searches, t, agent_config.record_extraction.profile_columns
            )
        return await ExtractionAnswer.table(extracted, ctx.query, displayer, understood)
