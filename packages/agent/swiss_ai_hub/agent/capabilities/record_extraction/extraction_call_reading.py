from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent, ToolCallApprovedEvent, ToolResultEvent
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentListing
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_tool_arguments import (
    ExtractRecordsToolArguments,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest

_UNREADABLE = (
    "The request could not be read as a table request, so nothing was extracted. Call extract_records again with the "
    "whole request in words: which documents (collection or folder, kind, period, condition) and which columns."
)
_NO_COLUMNS = (
    "The request names no columns, so nothing was extracted. Call extract_records again with the request and the "
    "values each row should hold, e.g. 'columns: invoice number, date, amount'."
)


class ExtractionCallReading:
    """A model's `extract_records` call read like the Knowledge Extraction Agent's chat message: the request in words
    through `WholeScopeRequest`, over the run's scope, so the call gets periods, document conditions, types and
    attributes from its words, and every document in scope at the places it names is read."""

    @staticmethod
    async def read(
        call: ToolCallApprovedEvent,
        request: str,
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        config: RecordExtractionFields,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
    ) -> ExtractionRequestAnswer | ToolResultEvent:
        """The request as read, or the result telling the model why nothing was extracted. The calling model's own
        instructions already shaped the request, so the reading adds none."""
        history = [ChatMessage(role=MessageRole.USER, content=request)]
        reading = await WholeScopeRequest.read(
            history,
            scope,
            listing,
            config.llm,
            None,
            False,
            displayer,
            user,
            t,
            widens_period_folders=True,
            profile_columns=config.record_extraction.profile_columns,
        )
        if reading is None or not reading.is_table_request:
            return ExtractionCallReading.result(call, _UNREADABLE)
        if not reading.fields.strip():
            return ExtractionCallReading.result(call, _NO_COLUMNS)
        if (refusal := TypeBoundary.refusal(reading, scope, t)) is not None:
            return ExtractionCallReading.result(call, refusal)
        return reading

    @staticmethod
    def extraction(
        call: ToolCallApprovedEvent,
        reading: ExtractionRequestAnswer,
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        t: LocaleHandler,
    ) -> ExtractRecordsEvent | ToolResultEvent:
        """The extraction of the request as read, its reading stated in the summary the model and the user read, or
        the result naming places that hold nothing."""
        understood = UnderstoodRequest.text(reading, scope, False, t)
        extraction = WholeScopeRequest.extraction_of(reading, scope, listing, t, [understood])
        if isinstance(extraction, str):
            return ExtractionCallReading.result(call, extraction)
        return extraction.model_copy(update={"tool_call_id": call.tool_call_id})

    @staticmethod
    def as_arguments(reading: ExtractionRequestAnswer) -> ExtractRecordsToolArguments:
        """The reading as the request form shows it: places, rows and columns; the period, types and the document
        condition ride on the form's reading."""
        return ExtractRecordsToolArguments(
            any_of=reading.selection.any_of,
            fields=reading.fields,
            instructions=reading.instructions,
            row_terms=reading.row_terms,
            document_terms=reading.document_terms,
        )

    @staticmethod
    def result(call: ToolCallApprovedEvent, content: str) -> ToolResultEvent:
        return ToolResultEvent(tool_call_id=call.tool_call_id, name=call.name, content=content)
