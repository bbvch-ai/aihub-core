import asyncio
from typing import ClassVar

from pydantic import ValidationError
from redis.asyncio import Redis
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import AccessChecker, UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    ExtractRecordsEvent,
    RecordsExtractedEvent,
    RunToolLoopEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolDefinition,
    ToolResultEvent,
)
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.capability import Capability
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.record_extraction.aggregatable_tables import AggregatableTables
from swiss_ai_hub.agent.capabilities.record_extraction.document_extracted_event import DocumentExtractedEvent
from swiss_ai_hub.agent.capabilities.record_extraction.document_extraction_requested_event import (
    DocumentExtractionRequestedEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.document_record_extraction import DocumentRecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_request import ExtractRecordsRequest
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form import ExtractionCallForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_request_event import (
    ExtractionCallFormRequestEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_response_event import (
    ExtractionCallFormResponseEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_reading import ExtractionCallReading
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_confirmation import ExtractionConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_form import FORM, ExtractionForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner import ExtractionPlanner
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answers import ExtractionRequestAnswers
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_table import ExtractionTable
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.record_extraction.records_tool_result import RecordsToolResult
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tool_loop.request_change import RequestChange
from swiss_ai_hub.agent.capabilities.tool_loop.request_changes import RequestChanges
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.capabilities.tool_loop.user_text import UserText
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.precondition import precondition
from swiss_ai_hub.agent.workflow.decorators.step import step

EXTRACT_RECORDS_TOOL = "extract_records"
# The user, not the model, confirms a sample: an answer that showed one cannot also extract the whole selection.
# The key holds the call that used up this answer: a sample, or the confirmed extraction itself.
_ANSWER_USED_KEY = "record_extraction:answer_used"
_ONE_EXTRACTION_PER_ANSWER = (
    "This answer has already shown a sample or extracted a confirmed selection; the rest waits for the user. Do not "
    "call extract_records with confirm_sample now: tell the user what the sample shows and ask whether to go on."
)


@precondition()
async def every_document_answered(
    extracted: DocumentExtractedEvent,
    results: list[DocumentExtractedEvent],
    done: list[RecordsExtractedEvent] | None = None,
) -> bool:
    """The extraction the arriving result belongs to has a result for every document and no table yet.

    Results are counted per extraction and by distinct request, never by equality: a run may extract twice, and an
    event delivered twice must not count twice.
    """
    run = extracted.run
    answered = {result.request_event_id for result in results if result.run.extraction_id == run.extraction_id}
    assembled = any(table.extraction_id == run.extraction_id for table in done or [])
    return len(answered) >= run.file_count and not assembled


@precondition()
async def extracts_records(call: ToolCallApprovedEvent) -> bool:
    return call.name == EXTRACT_RECORDS_TOOL


@precondition()
async def answers_an_extraction_call(extracted: RecordsExtractedEvent, decided: ToolCallsDecidedEvent) -> bool:
    return extracted.tool_call_id is not None and extracted.tool_call_id in decided.tool_call_ids


class RecordExtraction(Capability):
    """
    One table across many knowledge documents, every row naming the file it came from:

    - `extract(selection, fields, collections, instructions, row_terms)` is answered with `RecordsExtractedEvent`:
      the selection is resolved within the profile's glob and ceiling, the columns are designed from `fields`, and
      every document is extracted in parallel before one table is assembled and stored as a file. A document that
      fails is listed, never fatal. With a `document_condition`, a document whose start clearly fails it is skipped
      and listed with its reason, and one the model is unsure about is read whole with its rows marked for checking;
      `document_kinds` are judged the same way, on the title and opening, before anything is extracted.
      Where the profile asks (`ExtractionConfirmation`), a selection too large to extract unasked is sampled first,
      and `confirm_sample` extracts it whole once the user agrees; elsewhere a selection above the ceiling is not read.
    - In a tool set the model chooses when to extract (`extract_records`); where the profile asks, a new extraction is
      first asked back in the request form (`ExtractionCallForm`), which replaces the yes/no approval. The table then
      reaches the user from the result event itself, and the model reads its summary.
    """

    calls: ClassVar[dict] = {ExtractRecordsEvent: (RecordsExtractedEvent,)}
    required_config: ClassVar[type[RecordExtractionFields]] = RecordExtractionFields

    ExtractRequest = ExtractRecordsEvent
    Extracted = RecordsExtractedEvent

    tool_name: ClassVar[str] = EXTRACT_RECORDS_TOOL
    tool_config: ClassVar[type[RecordExtractionFields]] = RecordExtractionFields
    tool_options: ClassVar[ToolOptions] = ToolOptions(
        label=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.extract.label"),
        approval_summary=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.extract.approval"),
        # The request form asks every new extraction back; a yes/no approval on top would ask twice.
        default_approval=ToolApprovalPolicy.NEVER,
    )

    @classmethod
    def tool_definition(cls, context: ToolContext) -> ToolDefinition | None:
        """Offered when the profile lets the model work on documents and the user may read some to extract from."""
        config = context.agent_config
        if not isinstance(config, RecordExtractionFields) or not config.knowledge_documents.enabled:
            return None
        scope = KnowledgeDocumentScope.of(config, context.knowledge_references, context.access, context.t.locale)
        if not scope.collections:
            return None
        return ToolDefinition(
            name=EXTRACT_RECORDS_TOOL,
            description=context.t("agent.record_extraction.tools.extract.description"),
            parameters=ExtractRecordsRequest.model_json_schema(),
        )

    @staticmethod
    def confirm_sample(collections: list[BucketNamespacePair], notices: list[str] | None = None) -> ExtractRecordsEvent:
        """Every document of the selection this conversation showed a sample of, within the run's own collections."""
        return ExtractRecordsEvent(fields="", collections=collections, notices=list(notices or []), confirmed=True)

    @staticmethod
    def extract(
        selection: KnowledgeDocumentSelection,
        fields: str,
        collections: list[BucketNamespacePair],
        instructions: str | None = None,
        row_terms: str | None = None,
        notices: list[str] | None = None,
        cut_short: bool = False,
        document_terms: str | None = None,
        document_condition: str | None = None,
        record_kind: str | None = None,
        document_kinds: list[str] | None = None,
    ) -> ExtractRecordsEvent:
        return ExtractRecordsEvent(
            selection=selection,
            fields=fields,
            record_kind=record_kind,
            instructions=instructions,
            row_terms=row_terms,
            document_terms=document_terms,
            document_condition=document_condition,
            document_kinds=list(document_kinds or []),
            collections=collections,
            notices=list(notices or []),
            cut_short=cut_short,
        )

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.plan.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.plan.description"),
        icon="mdi:table-search",
    )
    async def plan_extraction_step(
        agent: Agent,
        request: ExtractRecordsEvent,
        config: RecordExtractionFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        thread: ThreadContext,
        run_context: RunContext,
        user: UserIdentity | None = None,
    ) -> list[DocumentExtractionRequestedEvent] | RecordsExtractedEvent:
        """Resolve the documents and design the columns, then ask for every document at once so they run in parallel.
        Where the profile asks, a selection too large to extract unasked gets a sample and waits in the conversation for
        the user's go-ahead; elsewhere one above the ceiling is not read, and the answer says how to narrow it."""
        asks = await ExtractionConfirmation.asks(config, run_context)
        return await ExtractionPlanner.plan(request, config, displayer, t, thread, user, asks)

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.extract.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.extract.description"),
        icon="mdi:file-table-outline",
    )
    async def extract_document_step(
        agent: Agent,
        request: DocumentExtractionRequestedEvent,
        config: RecordExtractionFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        redis: Redis,
        user: UserIdentity | None = None,
    ) -> DocumentExtractedEvent:
        """Extract one document's rows; it takes only its request, so it runs once per document."""
        return await DocumentRecordExtraction.extract(request, config, displayer, t, redis, user)

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.assemble.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.assemble.description"),
        icon="mdi:table-merge-cells",
        precondition=every_document_answered,
    )
    async def assemble_table_step(
        agent: Agent,
        extracted: DocumentExtractedEvent,
        results: list[DocumentExtractedEvent],
        t: LocaleHandler,
        user: UserIdentity | None = None,
    ) -> RecordsExtractedEvent:
        """Join every document of the extraction the arriving result completes into one table, stored whole as a file
        for the run's user and previewed on the event."""
        run = extracted.run
        own = [result for result in results if result.run.extraction_id == run.extraction_id]
        return await ExtractionTable.assemble(run, own, t, owner=user)

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.extract_as_tool.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.extract_as_tool.description"),
        icon="mdi:table-search",
        precondition=extracts_records,
    )
    async def extract_tool_call_step(
        agent: Agent,
        call: ToolCallApprovedEvent,
        request: RunToolLoopEvent,
        tool: RecordExtractionFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        run_context: RunContext,
        access: AccessChecker | None = None,
        user: UserIdentity | None = None,
    ) -> ExtractRecordsEvent | ToolResultEvent | ExtractionCallFormRequestEvent:
        """The model chose to extract: its request in words is read like the Knowledge Extraction Agent's message, over
        the collections of this run, and extracted as read. Where the profile asks, a new extraction is asked back in
        the request form first."""
        scope = await asyncio.to_thread(KnowledgeDocumentScope.of, tool, request.knowledge_references, access, t.locale)
        try:
            arguments = ExtractRecordsRequest.model_validate(call.arguments)
        except ValidationError as error:
            return ToolResultEvent(
                tool_call_id=call.tool_call_id, name=call.name, content=f"Invalid arguments: {error}", is_error=True
            )
        if arguments.confirm_sample:
            return await RecordExtraction._confirmed_sample(call, scope, run_context)
        listing = await WholeScopeRequest.listing(scope)
        user_text = await UserText.in_run(request.history, run_context)
        reading = await ExtractionCallReading.read(
            call, arguments.request, scope, listing, tool, displayer, user, t, user_text
        )
        if isinstance(reading, ToolResultEvent):
            return reading
        if not await ExtractionConfirmation.asks(tool, run_context):
            return ExtractionCallReading.extraction(call, reading, scope, listing, t)
        form = ExtractionCallForm(call=call, scope=scope, reading=reading, user_text=user_text)
        return await form.ask(ExtractionForm.places(listing.documents, t), run_context, t)

    @staticmethod
    async def _confirmed_sample(
        call: ToolCallApprovedEvent, scope: KnowledgeDocumentRunScope, run_context: RunContext
    ) -> ExtractRecordsEvent | ToolResultEvent:
        """The whole selection of the sample, unless another call used up this answer."""
        claimed = await run_context.set_if_absent(_ANSWER_USED_KEY, call.tool_call_id)
        if not claimed and await run_context.get(_ANSWER_USED_KEY) != call.tool_call_id:
            return ExtractionCallReading.result(call, _ONE_EXTRACTION_PER_ANSWER)
        event = RecordExtraction.confirm_sample(scope.pairs())
        return event.model_copy(update={"tool_call_id": call.tool_call_id})

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.answer_form.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.answer_form.description"),
        icon="mdi:form-select",
    )
    async def answer_extraction_form_step(
        agent: Agent,
        response: ExtractionCallFormResponseEvent,
        config: RecordExtractionFields,
        displayer: EventDisplayer,
        t: LocaleHandler,
        run_context: RunContext,
        user: UserIdentity | None = None,
    ) -> ExtractRecordsEvent | ToolResultEvent:
        """Run the extraction the user confirmed or corrected, with no second form; a decline, or a reply that is no
        table request, goes back to the model as the call's result. A changed request is noted for the loop, which
        adds it to the user's message: the model otherwise goes on with the request as first written. What the user
        typed is noted on every path, so a folder named there counts as theirs in a later call."""
        form = await ExtractionCallForm.pending(response, run_context)
        if ExtractionForm.is_no(response.response):
            return ExtractionCallReading.result(form.call, t(f"{FORM}.declined"))
        listing = await WholeScopeRequest.listing(form.scope)
        reading = await ExtractionCallReading.answered(form, response, listing, config, displayer, user, t)
        answers = ExtractionRequestAnswers.of(response.response, form.reading, t)
        if isinstance(reading, ToolResultEvent):
            if answers.typed:
                words = RequestChange(user_words=answers.typed)
                await RequestChanges.note(form.call.tool_call_id, words, run_context)
            return reading
        extraction = ExtractionCallReading.extraction(form.call, reading, form.scope, listing, t)
        if not answers.changes_the_request:
            return extraction
        table = ExtractRecordsRequest.model_validate(form.call.arguments).request
        change = RequestChange(
            text=UnderstoodRequest.changed(reading, table, answers.typed, t), user_words=answers.typed
        )
        await RequestChanges.note(form.call.tool_call_id, change, run_context)
        if isinstance(extraction, ToolResultEvent):
            reason = RecordsToolResult.without_table_after_a_change(extraction.content)
            return extraction.model_copy(update={"content": reason})
        return extraction

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.answer_tool_call.name"),
        description=AgentLocaleString.from_i18n_path("agent.record_extraction.steps.answer_tool_call.description"),
        icon="mdi:table-arrow-left",
        precondition=answers_an_extraction_call,
    )
    async def extract_tool_result_step(
        agent: Agent,
        extracted: RecordsExtractedEvent,
        decided: ToolCallsDecidedEvent,
        run_context: RunContext,
        thread: ThreadContext,
        agent_config: AgentConfig,
        t: LocaleHandler,
    ) -> ToolResultEvent:
        """Hand the extraction back to the loop: the summary and the first rows for the model, which must not retype
        the table the user is already shown. A sample uses up the answer, so the model cannot extract the whole
        selection before the user agrees. Where the loop can aggregate tables, the table is kept for it in the
        thread, so a later turn computes over it without extracting again."""
        if extracted.awaiting_confirmation:
            await run_context.set(_ANSWER_USED_KEY, extracted.tool_call_id)
        table_tools = await AggregatableTables.keep(extracted, agent, agent_config, run_context, thread, t.locale)
        noted = (await RequestChanges.noted(run_context)).get(extracted.tool_call_id)
        changed = noted is not None and noted.text is not None
        return ToolResultEvent(
            tool_call_id=extracted.tool_call_id or "",
            name=EXTRACT_RECORDS_TOOL,
            content=await LostTables.noted(
                RecordsToolResult.content(extracted, table_tools, changed_in_form=changed), run_context
            ),
        )
