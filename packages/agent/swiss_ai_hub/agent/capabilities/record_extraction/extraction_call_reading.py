from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent, ToolCallApprovedEvent, ToolResultEvent
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentListing
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_request import ExtractRecordsRequest
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form import ExtractionCallForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_response_event import (
    ExtractionCallFormResponseEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_form import FORM, ExtractionForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answers import ExtractionRequestAnswers
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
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
_NO_COLUMNS_AFTER_A_REPLY = (
    'The user answered the request form for this extraction with: "{reply}". With this answer the request names no '
    "columns, so nothing was extracted. Act on what the user wrote; when they still want the table, call "
    "extract_records again with the whole request as they changed it and the values each row should hold, e.g. "
    "'columns: invoice number, date, amount'."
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
        user_text: Annotated[str, "Everything the user wrote; the request is the calling model's words"],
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
            user_text=user_text,
        )
        if reading is None or not reading.is_table_request:
            return ExtractionCallReading.result(call, _UNREADABLE)
        if not reading.fields.strip():
            return ExtractionCallReading.result(call, _NO_COLUMNS)
        if (outside := CollectionBoundary.refusal(reading, scope, t)) is not None:
            return ExtractionCallReading.result(call, outside)
        if (refusal := TypeBoundary.refusal(reading, scope, t)) is not None:
            return ExtractionCallReading.result(call, refusal)
        return reading

    @staticmethod
    async def answered(
        form: ExtractionCallForm,
        response: ExtractionCallFormResponseEvent,
        listing: KnowledgeDocumentListing,
        config: RecordExtractionFields,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
    ) -> ExtractionRequestAnswer | ToolResultEvent:
        """The request as the user confirmed or corrected it. What the user wrote is read once more after the form,
        with no second form. A result instead asks the model for a new call: the reply is no table request, or it
        leaves no columns. Both quote the reply, or the new call would repeat the request as it was before.

        A typed reply loses the date folders that repeat the period like the first reading: the conversation before
        the form is the calling model's request, so the second reading may bring back a folder only the model wrote.
        A folder that repeats the period understood before goes too, as the correction may replace or drop that
        period. Only what the user typed keeps one: a dialog's correction also holds the Location as understood. A
        Location written into the dialog is read as written."""
        answers = ExtractionRequestAnswers.of(response.response, form.reading, t)
        profile_columns = config.record_extraction.profile_columns
        reading: ExtractionRequestAnswer | None = answers.reading
        if answers.correction is not None:
            request = ExtractRecordsRequest.model_validate(form.call.arguments).request
            history = ExtractionRequestReading.with_answer(
                [ChatMessage(role=MessageRole.USER, content=request)],
                response.request_event.question,
                answers.correction,
            )
            widens = answers.keeps_location or ExtractionForm.dialog_answers(response.response) is None
            user_text = f"{form.user_text}\n{answers.typed}"
            reading = await WholeScopeRequest.read(
                history,
                form.scope,
                listing,
                config.llm,
                None,
                False,
                displayer,
                user,
                t,
                widens_period_folders=widens,
                profile_columns=profile_columns,
                user_text=user_text,
                written_location=answers.written_location,
            )
            if reading is not None and widens:
                reading = ExtractionCallReading._without_folders_of(form.reading, reading, user_text)
        if reading is None or not reading.is_table_request:
            return ExtractionCallReading.result(form.call, t(f"{FORM}.rewritten", reply=answers.correction))
        reading = answers.applied(reading).with_profile_columns(profile_columns)
        if reading.fields.strip():
            return reading
        if answers.correction is None:
            return ExtractionCallReading.result(form.call, _NO_COLUMNS)
        return ExtractionCallReading.result(form.call, _NO_COLUMNS_AFTER_A_REPLY.format(reply=answers.correction))

    @staticmethod
    def _without_folders_of(
        understood: ExtractionRequestAnswer, reading: ExtractionRequestAnswer, user_text: str
    ) -> ExtractionRequestAnswer:
        """The second reading without the date folders that only repeat the period understood before the form."""
        period = {"period_start": understood.period_start, "period_end": understood.period_end}
        widened = reading.model_copy(update=period).without_period_folders(user_text)
        return reading.model_copy(update={"locations": widened.locations})

    @staticmethod
    def extraction(
        call: ToolCallApprovedEvent,
        reading: ExtractionRequestAnswer,
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        t: LocaleHandler,
    ) -> ExtractRecordsEvent | ToolResultEvent:
        """The extraction of the request as read, its reading stated in the summary the model and the user read, or
        the result saying why there is none: only collections or types the profile does not read, which a correction in
        the form may name too, or places that hold nothing."""
        if (outside := CollectionBoundary.refusal(reading, scope, t)) is not None:
            return ExtractionCallReading.result(call, outside)
        if (refusal := TypeBoundary.refusal(reading, scope, t)) is not None:
            return ExtractionCallReading.result(call, refusal)
        understood = UnderstoodRequest.text(reading, scope, False, t)
        extraction = WholeScopeRequest.extraction_of(reading, scope, listing, t, [understood])
        if isinstance(extraction, str):
            return ExtractionCallReading.result(call, extraction)
        return extraction.model_copy(update={"tool_call_id": call.tool_call_id})

    @staticmethod
    def result(call: ToolCallApprovedEvent, content: str) -> ToolResultEvent:
        return ToolResultEvent(tool_call_id=call.tool_call_id, name=call.name, content=content)
