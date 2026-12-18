import json
from typing import Annotated, Any, Self, override

from pydantic import BaseModel, Discriminator, Field, Tag
from swiss_ai_hub.core.events.agent import (
    AddMemoryToChatHistoryEvent,
    AddOrganizationMemoryToChatHistoryEvent,
    AddUserMemoryToChatHistoryEvent,
    AgentEvent,
    AgentInTheLoopExceptionEvent,
    AgentInTheLoopRequestEvent,
    AgentInTheLoopResponseEvent,
    AgentInTheLoopTimeoutEvent,
    AgentSuitabilityAcceptEvent,
    AgentSuitabilityRejectEvent,
    AttachedFileEvent,
    AttachedFilesReadEvent,
    BaseRetrieveMemoryEvent,
    BaseStoreMemoryEvent,
    BotInTheLoopTimeoutEvent,
    ChainEvent,
    ChunkEvent,
    CompleteConversationEvent,
    ComposeContextEvent,
    ContextComposedEvent,
    ContextInsufficientRejectEvent,
    ContextSufficientAcceptEvent,
    ContextualizeConversationEvent,
    ConversationContextualizedEvent,
    ConversationTitleEvent,
    CronStartEvent,
    DelegatedProgressEvent,
    DisplayEvent,
    EmbeddingEvent,
    ExceptionEvent,
    ExtractRecordsEvent,
    FetchWebPagesEvent,
    FewShotAcceptEvent,
    FewShotRejectEvent,
    FollowUpQuestionsEvent,
    GuardAcceptEvent,
    GuardEvent,
    GuardRejectionEvent,
    HumanInTheLoopChatRequestEvent,
    HumanInTheLoopChatResponseEvent,
    HumanInTheLoopChatTimeoutEvent,
    HumanInTheLoopConfirmationRequestEvent,
    HumanInTheLoopConfirmationResponseEvent,
    HumanInTheLoopConfirmationTimeoutEvent,
    HumanInTheLoopInputRequestEvent,
    HumanInTheLoopInputResponseEvent,
    HumanInTheLoopInputTimeoutEvent,
    HumanInTheLoopQuestionsRequestEvent,
    HumanInTheLoopRequestEvent,
    HumanInTheLoopResponseEvent,
    HumanInTheLoopTimeoutEvent,
    KnowledgeSearchedEvent,
    LimitChatHistoryEvent,
    LLMCostEvent,
    LLMEvent,
    LLMStopEvent,
    MailBatchClassifiedEvent,
    MailBatchDraftedEvent,
    MailFetchedEvent,
    MailMovedEvent,
    MemoryRecalledEvent,
    MemoryStorageRequestedEvent,
    MetaQuestionDetectedEvent,
    NotAMetaQuestionEvent,
    NoticeEvent,
    RAGFailureStopEvent,
    RAGStartEvent,
    RAGSuccessStopEvent,
    ReadAttachedFilesEvent,
    RecallMemoryEvent,
    RecordsExtractedEvent,
    RefusalStopEvent,
    RerankerEvent,
    RetrieveOrganizationMemoryEvent,
    RetrieverEvent,
    RetrieveUserMemoryEvent,
    RouterEvent,
    RunToolLoopEvent,
    SandboxFileDisplayedEvent,
    SearchKnowledgeEvent,
    SearchWebEvent,
    SemanticEvent,
    SensitiveInfoAcceptEvent,
    SensitiveInfoRejectEvent,
    StandaloneQuestionCondenserEvent,
    StartEvent,
    StopEvent,
    StoreOrganizationMemoryEvent,
    StoreUserMemoryEvent,
    ThoughtEvent,
    ToolApprovalRequestEvent,
    ToolApprovalResponseEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolEvent,
    ToolLoopCondensedEvent,
    ToolLoopFinishedEvent,
    ToolLoopIterationEvent,
    ToolLoopStatusEvent,
    ToolResultEvent,
    UnreadMailListedEvent,
    UserMessageEvent,
    WebPagesFetchedEvent,
    WebSearchedEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity

# Import all events here that the frontend should be able to display
DisplayEvents = (
    Annotated[StartEvent, Tag("StartEvent")]
    | Annotated[AgentInTheLoopResponseEvent, Tag("AgentInTheLoopResponseEvent")]
    | Annotated[HumanInTheLoopInputRequestEvent, Tag("HumanInTheLoopInputRequestEvent")]
    | Annotated[ToolApprovalRequestEvent, Tag("ToolApprovalRequestEvent")]
    | Annotated[HumanInTheLoopConfirmationRequestEvent, Tag("HumanInTheLoopConfirmationRequestEvent")]
    | Annotated[HumanInTheLoopQuestionsRequestEvent, Tag("HumanInTheLoopQuestionsRequestEvent")]
    | Annotated[HumanInTheLoopChatRequestEvent, Tag("HumanInTheLoopChatRequestEvent")]
    | Annotated[HumanInTheLoopRequestEvent, Tag("HumanInTheLoopRequestEvent")]
    | Annotated[AgentInTheLoopRequestEvent, Tag("AgentInTheLoopRequestEvent")]
    | Annotated[AgentInTheLoopExceptionEvent, Tag("AgentInTheLoopExceptionEvent")]
    | Annotated[AgentInTheLoopTimeoutEvent, Tag("AgentInTheLoopTimeoutEvent")]
    | Annotated[HumanInTheLoopChatTimeoutEvent, Tag("HumanInTheLoopChatTimeoutEvent")]
    | Annotated[HumanInTheLoopConfirmationTimeoutEvent, Tag("HumanInTheLoopConfirmationTimeoutEvent")]
    | Annotated[HumanInTheLoopInputTimeoutEvent, Tag("HumanInTheLoopInputTimeoutEvent")]
    | Annotated[DelegatedProgressEvent, Tag("DelegatedProgressEvent")]
    | Annotated[HumanInTheLoopTimeoutEvent, Tag("HumanInTheLoopTimeoutEvent")]
    | Annotated[BotInTheLoopTimeoutEvent, Tag("BotInTheLoopTimeoutEvent")]
    | Annotated[HumanInTheLoopInputResponseEvent, Tag("HumanInTheLoopInputResponseEvent")]
    | Annotated[ToolApprovalResponseEvent, Tag("ToolApprovalResponseEvent")]
    | Annotated[HumanInTheLoopConfirmationResponseEvent, Tag("HumanInTheLoopConfirmationResponseEvent")]
    | Annotated[HumanInTheLoopChatResponseEvent, Tag("HumanInTheLoopChatResponseEvent")]
    | Annotated[HumanInTheLoopResponseEvent, Tag("HumanInTheLoopResponseEvent")]
    | Annotated[LimitChatHistoryEvent, Tag("LimitChatHistoryEvent")]
    | Annotated[AddMemoryToChatHistoryEvent, Tag("AddMemoryToChatHistoryEvent")]
    | Annotated[ContextComposedEvent, Tag("ContextComposedEvent")]
    | Annotated[ContextualizeConversationEvent, Tag("ContextualizeConversationEvent")]
    | Annotated[ConversationContextualizedEvent, Tag("ConversationContextualizedEvent")]
    | Annotated[ComposeContextEvent, Tag("ComposeContextEvent")]
    | Annotated[CompleteConversationEvent, Tag("CompleteConversationEvent")]
    | Annotated[NotAMetaQuestionEvent, Tag("NotAMetaQuestionEvent")]
    | Annotated[RecallMemoryEvent, Tag("RecallMemoryEvent")]
    | Annotated[MemoryRecalledEvent, Tag("MemoryRecalledEvent")]
    | Annotated[MemoryStorageRequestedEvent, Tag("MemoryStorageRequestedEvent")]
    | Annotated[SearchKnowledgeEvent, Tag("SearchKnowledgeEvent")]
    | Annotated[FetchWebPagesEvent, Tag("FetchWebPagesEvent")]
    | Annotated[SearchWebEvent, Tag("SearchWebEvent")]
    | Annotated[ExtractRecordsEvent, Tag("ExtractRecordsEvent")]
    | Annotated[ReadAttachedFilesEvent, Tag("ReadAttachedFilesEvent")]
    | Annotated[AttachedFilesReadEvent, Tag("AttachedFilesReadEvent")]
    | Annotated[RunToolLoopEvent, Tag("RunToolLoopEvent")]
    | Annotated[ToolLoopIterationEvent, Tag("ToolLoopIterationEvent")]
    | Annotated[ToolCallsDecidedEvent, Tag("ToolCallsDecidedEvent")]
    | Annotated[ToolCallApprovedEvent, Tag("ToolCallApprovedEvent")]
    | Annotated[ToolLoopFinishedEvent, Tag("ToolLoopFinishedEvent")]
    | Annotated[AddUserMemoryToChatHistoryEvent, Tag("AddUserMemoryToChatHistoryEvent")]
    | Annotated[AddOrganizationMemoryToChatHistoryEvent, Tag("AddOrganizationMemoryToChatHistoryEvent")]
    | Annotated[StandaloneQuestionCondenserEvent, Tag("StandaloneQuestionCondenserEvent")]
    | Annotated[LLMCostEvent, Tag("LLMCostEvent")]
    | Annotated[ChunkEvent, Tag("ChunkEvent")]
    | Annotated[ThoughtEvent, Tag("ThoughtEvent")]
    | Annotated[AttachedFileEvent, Tag("AttachedFileEvent")]
    | Annotated[KnowledgeSearchedEvent, Tag("KnowledgeSearchedEvent")]
    | Annotated[WebPagesFetchedEvent, Tag("WebPagesFetchedEvent")]
    | Annotated[WebSearchedEvent, Tag("WebSearchedEvent")]
    | Annotated[RecordsExtractedEvent, Tag("RecordsExtractedEvent")]
    | Annotated[ToolResultEvent, Tag("ToolResultEvent")]
    | Annotated[ToolLoopStatusEvent, Tag("ToolLoopStatusEvent")]
    | Annotated[ToolLoopCondensedEvent, Tag("ToolLoopCondensedEvent")]
    | Annotated[SandboxFileDisplayedEvent, Tag("SandboxFileDisplayedEvent")]
    | Annotated[ConversationTitleEvent, Tag("ConversationTitleEvent")]
    | Annotated[FollowUpQuestionsEvent, Tag("FollowUpQuestionsEvent")]
    | Annotated[NoticeEvent, Tag("NoticeEvent")]
    | Annotated[GuardEvent, Tag("GuardEvent")]
    | Annotated[RouterEvent, Tag("RouterEvent")]
    | Annotated[GuardRejectionEvent, Tag("GuardRejectionEvent")]
    | Annotated[SemanticEvent, Tag("SemanticEvent")]
    | Annotated[AgentEvent, Tag("AgentEvent")]
    | Annotated[ChainEvent, Tag("ChainEvent")]
    | Annotated[EmbeddingEvent, Tag("EmbeddingEvent")]
    | Annotated[LLMEvent, Tag("LLMEvent")]
    | Annotated[LLMStopEvent, Tag("LLMStopEvent")]
    | Annotated[RefusalStopEvent, Tag("RefusalStopEvent")]
    | Annotated[MetaQuestionDetectedEvent, Tag("MetaQuestionDetectedEvent")]
    | Annotated[RerankerEvent, Tag("RerankerEvent")]
    | Annotated[RetrieverEvent, Tag("RetrieverEvent")]
    | Annotated[ToolEvent, Tag("ToolEvent")]
    | Annotated[UserMessageEvent, Tag("UserMessageEvent")]
    | Annotated[RAGStartEvent, Tag("RAGStartEvent")]
    | Annotated[CronStartEvent, Tag("CronStartEvent")]
    | Annotated[ExceptionEvent, Tag("ExceptionEvent")]
    | Annotated[RAGSuccessStopEvent, Tag("RAGSuccessStopEvent")]
    | Annotated[RAGFailureStopEvent, Tag("RAGFailureStopEvent")]
    | Annotated[StopEvent, Tag("StopEvent")]
    | Annotated[DisplayEvent, Tag("DisplayEvent")]
    | Annotated[GuardAcceptEvent, Tag("GuardAcceptEvent")]
    | Annotated[AgentSuitabilityAcceptEvent, Tag("AgentSuitabilityAcceptEvent")]
    | Annotated[AgentSuitabilityRejectEvent, Tag("AgentSuitabilityRejectEvent")]
    | Annotated[ContextSufficientAcceptEvent, Tag("ContextSufficientAcceptEvent")]
    | Annotated[ContextInsufficientRejectEvent, Tag("ContextInsufficientRejectEvent")]
    | Annotated[FewShotAcceptEvent, Tag("FewShotAcceptEvent")]
    | Annotated[FewShotRejectEvent, Tag("FewShotRejectEvent")]
    | Annotated[SensitiveInfoAcceptEvent, Tag("SensitiveInfoAcceptEvent")]
    | Annotated[SensitiveInfoRejectEvent, Tag("SensitiveInfoRejectEvent")]
    | Annotated[StoreUserMemoryEvent, Tag("StoreUserMemoryEvent")]
    | Annotated[BaseRetrieveMemoryEvent, Tag("BaseRetrieveMemoryEvent")]
    | Annotated[BaseStoreMemoryEvent, Tag("BaseStoreMemoryEvent")]
    | Annotated[RetrieveOrganizationMemoryEvent, Tag("RetrieveOrganizationMemoryEvent")]
    | Annotated[RetrieveUserMemoryEvent, Tag("RetrieveUserMemoryEvent")]
    | Annotated[StoreOrganizationMemoryEvent, Tag("StoreOrganizationMemoryEvent")]
    | Annotated[UnreadMailListedEvent, Tag("UnreadMailListedEvent")]
    | Annotated[MailFetchedEvent, Tag("MailFetchedEvent")]
    | Annotated[MailMovedEvent, Tag("MailMovedEvent")]
    | Annotated[MailBatchDraftedEvent, Tag("MailBatchDraftedEvent")]
    | Annotated[MailBatchClassifiedEvent, Tag("MailBatchClassifiedEvent")]
)


def event_discriminator(event: DisplayEvent) -> str:
    valid_tags = [arg.__metadata__[0].tag for arg in DisplayEvents.__args__]

    # Return "DisplayEvent" if _event_name is missing or not in valid_tags
    if not hasattr(event, "_event_name"):
        return "DisplayEvent"

    if event._event_name in valid_tags:
        return event._event_name

    for event_name in event._parent_event_names:
        if event_name in valid_tags:
            return event_name

    return "DisplayEvent"


class ContextualizedAgentEvent(BaseModel):
    """
    Wraps an agent event with context information like the agent's class, ID, and thread ID.
    This is necessary as the event payload itself is independent of the topic context through
    which the event was published.
    This class ensures that both the information from the topic context and the event itself is bundled
    together.
    """

    locale: Annotated[
        str,
        Field(
            description="The locale in which event name and description is returned.",
        ),
    ] = LocaleHandler.DEFAULT_LOCALE
    event_display_name: Annotated[str, Field(description="Display name for the event")]
    event_display_description: Annotated[str, Field(description="Display description for the event")]

    agent_class: Annotated[str, Field(description="The agent class responsible for this event.")]
    agent_id: Annotated[str, Field(description="Unique identifier of the agent instance that produced the event.")]
    thread_id: Annotated[
        str, Field(description="Thread identifier linking events to a particular conversation or workflow.")
    ]
    display_id: Annotated[str, Field(description="Display session ID, used to group events for the UI.")]
    run_id: Annotated[str, Field(description="Optional run ID if the event is associated with a particular run.")]
    event_type: Annotated[str, Field(description="Type of the event (default: 'display_event').")]
    event_name: Annotated[str, Field(description="Name of the event, indicating its subtype or category.")]
    event_id: Annotated[str, Field(description="Unique identifier of this event instance.")]
    event: Annotated[
        DisplayEvents,
        Field(
            description="Data of the event itself.",
            discriminator=Discriminator(event_discriminator),
        ),
    ]

    @classmethod
    def from_persisted_event(cls, persisted_event: PersistedAgentEventEntity, locale: str | None = None) -> Self:
        """
        Construct a ContextualizedAgentEvent from a PersistedAgentEventEntity, converting persisted event data
        into a client-ready format.
        """
        locale_handler = LocaleHandler(locale=locale)
        display_event = DisplayEvent.deserialize_event(persisted_event.event_data)
        return cls(
            locale=locale or locale_handler.DEFAULT_LOCALE,
            agent_class=persisted_event.agent_class,
            agent_id=persisted_event.agent_id,
            thread_id=persisted_event.thread_id,
            display_id=persisted_event.display_id,
            run_id=persisted_event.run_id,
            event_type=persisted_event.event_type,
            event_name=persisted_event.event_name,
            event_id=persisted_event.event_id,
            event=display_event,
            event_display_name=locale_handler.extract(display_event.display_name),
            event_display_description=locale_handler.extract(display_event.display_description),
        )

    @override
    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        """
        Serializes the event into a dictionary. If this event was originally unknown,
        merges the original data with the known fields so nothing is lost.
        """
        data = super().model_dump(**kwargs)
        return {**data, "event": self.event.model_dump(**kwargs)}

    @override
    def model_dump_json(self, **kwargs: Any) -> str:
        """
        Serializes the event into a JSON string. If this event was originally unknown,
        merges the original data with the known fields so nothing is lost.
        """
        return json.dumps(self.model_dump(**kwargs), default=str)
