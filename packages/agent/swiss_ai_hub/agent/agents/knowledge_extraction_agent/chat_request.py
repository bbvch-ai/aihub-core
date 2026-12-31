from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentListing
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_notices import ExtractionNotices
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction import RecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.sample_awaiting_confirmation import SampleAwaitingConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.unreadable_profile_instructions_error import (
    UnreadableProfileInstructionsError,
)
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest

_MESSAGES = "agent.knowledge_extraction_agent.messages"


class ChatRequest:
    """The agent's chat message read as a table request with the profile's instructions, or as the confirmation of a
    waiting sample: only a reading tells a "yes" to a waiting sample from a new request."""

    @staticmethod
    async def reading(
        history: list[ChatMessage],
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        agent_config: KnowledgeExtractionAgentConfig,
        awaiting: SampleAwaitingConfirmation | None,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
        locale: str,
    ) -> ExtractRecordsEvent | ExtractionRequestAnswer | str:
        """The confirmation of the waiting sample, the request as read, or the notice to answer with instead."""
        reading = await ChatRequest.read(
            history, scope, listing, agent_config, awaiting is not None, displayer, user, t, locale, True
        )
        if isinstance(reading, str):
            return reading
        if awaiting is not None and reading is not None and reading.confirms_sample:
            return RecordExtraction.confirm_sample(scope.pairs(), ExtractionNotices.for_table(scope, False, t))
        if reading is None:
            return t(f"{_MESSAGES}.no_request")
        if not reading.is_table_request:
            return t(f"{_MESSAGES}.not_a_table_request")
        return reading

    @staticmethod
    async def read(
        history: list[ChatMessage],
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        agent_config: KnowledgeExtractionAgentConfig,
        awaiting_sample: bool,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
        locale: str,
        widens_period_folders: bool = False,
        written_location: str | None = None,
    ) -> ExtractionRequestAnswer | str | None:
        """`WholeScopeRequest.read` with this profile's model, columns and instructions in the run's locale, or the
        notice that those instructions could not be read: rewording the message would not help."""
        try:
            return await WholeScopeRequest.read(
                history,
                scope,
                listing,
                agent_config.llm,
                agent_config.instructions_in(locale),
                awaiting_sample,
                displayer,
                user,
                t,
                widens_period_folders=widens_period_folders,
                written_location=written_location,
                profile_columns=agent_config.record_extraction.profile_columns,
            )
        except UnreadableProfileInstructionsError:
            return t(f"{_MESSAGES}.unreadable_instructions")
