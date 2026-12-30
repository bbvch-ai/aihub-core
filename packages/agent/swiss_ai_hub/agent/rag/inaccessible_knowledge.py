import asyncio

from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    KnowledgeReference,
    LLMEvent,
    Message,
    NoticeKind,
    NoticeSeverity,
    RAGFailureReason,
    RAGFailureStopEvent,
)
from swiss_ai_hub.core.generative_ai import KnowledgeCollectionLabel
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.run.run_notice import RunNotice


class InaccessibleKnowledge:
    """What a RAG run tells its asking user about collections it may not read: all of them ends the run, some of them
    is named ahead of an answer they may be missing from. Both as a notice, which chat clients show apart from the
    answer."""

    _SKIPPED_LABELS_KEY = "skipped_knowledge_labels"

    @staticmethod
    async def answer(
        refused: list[KnowledgeReference], model_name: str, displayer: EventDisplayer, t: LocaleHandler
    ) -> Conversation.CompleteRequest:
        """Say why nothing was searched, since an empty retrieval would read as "the documents do not cover this".

        The answer stays empty for the user, who reads the notice; the conversation keeps the reason and the
        collections, so the model knows on a later turn why nothing was answered and what to request access to.
        """
        labels = await InaccessibleKnowledge.labels_of(refused, t)
        reason = t("agent.rag_agent.messages.no_accessible_knowledge")
        hint = t("agent.base_agent.notice.access_hint")
        await displayer.display_notice(
            NoticeKind.NO_ACCESSIBLE_KNOWLEDGE, reason, items=labels, severity=NoticeSeverity.WARNING, hint=hint
        )
        said = "\n".join([reason, *(f"- {label}" for label in labels), hint])
        answer = LLMEvent(output_messages=[Message.from_string(role="assistant", content=said, name=model_name)])
        stop = RAGFailureStopEvent(reason=RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE, answer=said)
        return Conversation.complete(answer=answer, stop=stop)

    @staticmethod
    async def note_skipped(refused: list[KnowledgeReference], displayer: EventDisplayer, t: LocaleHandler) -> None:
        """Names the collections left out, since the answer would otherwise read as complete."""
        await InaccessibleKnowledge.note_labels(await InaccessibleKnowledge.labels_of(refused, t), displayer, t)

    @staticmethod
    async def remember_skipped(refused: list[KnowledgeReference], run_context: RunContext, t: LocaleHandler) -> None:
        """Keeps the collections left out until the run knows whether the readable ones answer the question."""
        labels = await InaccessibleKnowledge.labels_of(refused, t)
        await run_context.set(InaccessibleKnowledge._SKIPPED_LABELS_KEY, labels)

    @staticmethod
    async def note_remembered(run_context: RunContext, displayer: EventDisplayer, t: LocaleHandler) -> None:
        """Names the collections kept by `remember_skipped`, once the readable ones turned out not to be enough."""
        labels = await run_context.get(InaccessibleKnowledge._SKIPPED_LABELS_KEY, [])
        await InaccessibleKnowledge.note_labels(labels, displayer, t, run_context)

    @staticmethod
    async def labels_of(refused: list[KnowledgeReference], t: LocaleHandler) -> list[str]:
        """The names the user knows the collections by, so an administrator can be asked for exactly these."""
        return await asyncio.to_thread(
            lambda: [KnowledgeCollectionLabel.of_reference(reference, t.locale) for reference in refused]
        )

    @staticmethod
    async def note_labels(
        labels: list[str], displayer: EventDisplayer, t: LocaleHandler, run_context: RunContext | None = None
    ) -> None:
        """Once per run for the same collections, since a model may search or read many times in one answer."""
        if not labels:
            return
        await RunNotice.show_once(
            run_context,
            displayer,
            NoticeKind.SKIPPED_KNOWLEDGE,
            t("agent.base_agent.notice.skipped_knowledge"),
            labels,
            severity=NoticeSeverity.WARNING,
            hint=t("agent.base_agent.notice.access_hint"),
        )
