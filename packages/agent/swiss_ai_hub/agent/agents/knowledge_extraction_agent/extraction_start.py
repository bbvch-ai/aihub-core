from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent, KnowledgeReference, RunToolLoopEvent, ToolLoopMode
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentListing
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_notices import ExtractionNotices
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form import ExtractionRequestForm
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tool_loop.tool_set import ToolSet
from swiss_ai_hub.agent.context.run.run_context import RunContext


class ExtractionStart:
    """Starts the extraction of a request as read, or as the user confirmed it in the form.

    The reading is kept in the run, where the search's selection and the answer find it, and shown as a thought. With
    discovery the model then searches for the documents; without, every document at the request's places is read.
    """

    @staticmethod
    async def of(
        reading: ExtractionRequestAnswer,
        history: list[ChatMessage],
        question: Annotated[str | None, "The form the user answered; None when nobody was asked"],
        tools: ToolSet,
        references: list[KnowledgeReference],
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        searches: bool,
        run_context: RunContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
    ) -> RunToolLoopEvent | ExtractRecordsEvent | str:
        """The search, the extraction, or the notice that the request's places hold nothing, its collections or types
        lie outside the profile's or it contradicts the profile's instructions. The search reads the request in its
        parts after the conversation, as the answer to the form or, unasked, to the request as read."""
        if (outside := CollectionBoundary.refusal(reading, scope, t)) is not None:
            return outside
        if (refusal := TypeBoundary.refusal(reading, scope, t)) is not None:
            return refusal
        if (conflict := ProfileBoundary.refusal(reading, t)) is not None:
            return conflict
        await ExtractionRequestForm.confirm(run_context, reading)
        parts = "\n".join(
            [
                *CollectionBoundary.lines(reading, scope, t),
                *ProfileBoundary.lines(reading, t),
                *ExtractionRequestParts.of(reading, t, searches).lines(t),
            ]
        )
        await displayer.display_thought(parts)
        if searches:
            asked = question or t("agent.record_extraction.request.understood")
            answered = ExtractionRequestReading.with_answer(history, asked, parts)
            loop = tools.run(answered, mode=ToolLoopMode.GATHER, knowledge_references=references)
            return loop.model_copy(update={"hands_back_results": False})
        notices = [
            *ExtractionNotices.for_calculation(reading.calculation, t),
            *ExtractionNotices.for_table(scope, False, t),
        ]
        return WholeScopeRequest.extraction_of(reading, scope, listing, t, notices)
