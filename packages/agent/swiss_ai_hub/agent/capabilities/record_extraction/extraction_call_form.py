from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import ToolCallApprovedEvent
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.topic_managers import AgentTopicManager
from swiss_ai_hub.core.topics import PartialAgentTopic

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_request_event import (
    ExtractionCallFormRequestEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_response_event import (
    ExtractionCallFormResponseEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_form import ExtractionForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.context.run.run_context import RunContext

_PENDING_KEY = "record_extraction:call_form:{request_id}"


class ExtractionCallForm(BaseModel):
    """The request form of a model's extraction call: the request as read, asked back in the Knowledge Extraction
    Agent's four parts before any document is read.

    The form replaces the yes/no approval of `extract_records`. The reading waits in the run for the answer, with the
    call, its scope and the user's own words, which `ExtractionCallReading.answered` applies the answer with.
    """

    call: Annotated[ToolCallApprovedEvent, Field(description="The call the form asks about.")]
    scope: Annotated[KnowledgeDocumentRunScope, Field(description="What the run may read, as the call was read over.")]
    reading: Annotated[ExtractionRequestAnswer, Field(description="The call's request as read.")]
    user_text: Annotated[
        str, Field(description="Everything the user wrote before the form; the request is the model's words.")
    ]

    request: ClassVar[type[ExtractionCallFormRequestEvent]] = ExtractionCallFormRequestEvent
    response: ClassVar[type[ExtractionCallFormResponseEvent]] = ExtractionCallFormResponseEvent

    async def ask(self, places: list[str], run_context: RunContext, t: LocaleHandler) -> ExtractionCallFormRequestEvent:
        """`places`: the collections and largest folders in scope, so the user can name one as the location."""
        parts = ExtractionRequestParts.of(self.reading, t).form(self.reading, places, t)
        event = ExtractionCallFormRequestEvent(
            question=ExtractionForm.text(parts, [], t),
            questions=ExtractionForm.questions(parts, [], t),
            topic=PartialAgentTopic(
                event_type=AgentTopicManager.CONTROL_EVENT,
                event_name=ExtractionCallFormResponseEvent.event_name_from_class(),
            ),
        )
        await run_context.set(_PENDING_KEY.format(request_id=event.event_id), self.model_dump(mode="json"))
        return event

    @classmethod
    async def pending(cls, response: ExtractionCallFormResponseEvent, run_context: RunContext) -> Self:
        return cls.model_validate(
            await run_context.get(_PENDING_KEY.format(request_id=response.request_event.event_id))
        )
