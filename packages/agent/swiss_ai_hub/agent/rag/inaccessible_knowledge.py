import asyncio

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import KnowledgeReference, LLMEvent, Message, RAGFailureReason, RAGFailureStopEvent
from swiss_ai_hub.core.generative_ai import KnowledgeCollectionLabel
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation


class InaccessibleKnowledge:
    """What a RAG run tells its asking user about collections it may not read: all of them ends the run, some of them
    is named ahead of the answer."""

    @staticmethod
    async def answer(model_name: str, displayer: EventDisplayer, t: LocaleHandler) -> Conversation.CompleteRequest:
        """Say why nothing was searched, since an empty retrieval would read as "the documents do not cover this"."""
        notice = t("agent.rag_agent.messages.no_accessible_knowledge")
        await displayer.display_chunk(notice, model_name=model_name)
        answer = LLMEvent(output_messages=[Message.from_string(role="assistant", content=notice, name=model_name)])
        stop = RAGFailureStopEvent(reason=RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE, answer=notice)
        return Conversation.complete(answer=answer, stop=stop)

    @staticmethod
    async def note_skipped(
        refused: list[KnowledgeReference], model_name: str, displayer: EventDisplayer, t: LocaleHandler
    ) -> None:
        """Names the collections left out before the answer, which would otherwise read as complete."""
        labels = await asyncio.to_thread(
            lambda: [KnowledgeCollectionLabel.of_reference(reference, t.locale) for reference in refused]
        )
        notice = t("agent.rag_agent.messages.skipped_inaccessible_knowledge", collections=", ".join(labels))
        await displayer.display_chunk(f"*{notice}*\n\n", model_name=model_name)
