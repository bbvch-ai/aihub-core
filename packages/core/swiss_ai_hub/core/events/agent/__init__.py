from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.events.agent.aitl.agent_delegation import AgentDelegation
    from swiss_ai_hub.core.events.agent.aitl.agent_delegation_deadline import AgentDelegationDeadline
    from swiss_ai_hub.core.events.agent.aitl.agent_in_the_loop import AgentInTheLoop
    from swiss_ai_hub.core.events.agent.aitl.exception.agent_in_the_loop_exception_event import (
        AgentInTheLoopExceptionEvent,
    )
    from swiss_ai_hub.core.events.agent.aitl.progress.delegated_progress_event import DelegatedProgressEvent
    from swiss_ai_hub.core.events.agent.aitl.request.agent_in_the_loop_request_event import AgentInTheLoopRequestEvent
    from swiss_ai_hub.core.events.agent.aitl.response.agent_in_the_loop_response_event import (
        AgentInTheLoopResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.aitl.timeout.agent_in_the_loop_timeout_event import AgentInTheLoopTimeoutEvent
    from swiss_ai_hub.core.events.agent.attached_file.attached_file_event import AttachedFileEvent
    from swiss_ai_hub.core.events.agent.attached_file.attached_file_status import AttachedFileStatus
    from swiss_ai_hub.core.events.agent.attached_file.attached_files_read_event import AttachedFilesReadEvent
    from swiss_ai_hub.core.events.agent.attached_file.read_attached_files_event import ReadAttachedFilesEvent
    from swiss_ai_hub.core.events.agent.bitl.bot_in_the_loop import BotInTheLoop
    from swiss_ai_hub.core.events.agent.bitl.request.bot_in_the_loop_request_event import (
        BotInTheLoopRequestEvent,
        SlackConfig,
        TeamsConfig,
    )
    from swiss_ai_hub.core.events.agent.bitl.response.bot_in_the_loop_response_event import (
        BotInTheLoopResponderInfo,
        BotInTheLoopResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.bitl.timeout.bot_in_the_loop_timeout_event import BotInTheLoopTimeoutEvent
    from swiss_ai_hub.core.events.agent.common.language_event import LanguageEvent
    from swiss_ai_hub.core.events.agent.common.limit_chat_history_event import LimitChatHistoryEvent
    from swiss_ai_hub.core.events.agent.common.standalone_question_condenser_event import (
        StandaloneQuestionCondenserEvent,
    )
    from swiss_ai_hub.core.events.agent.control.control_event import ControlEvent
    from swiss_ai_hub.core.events.agent.control.exception.exception_event import ExceptionEvent
    from swiss_ai_hub.core.events.agent.control.start.cron_start_event import CronStartEvent
    from swiss_ai_hub.core.events.agent.control.start.rag_start_event import RAGStartEvent
    from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
    from swiss_ai_hub.core.events.agent.control.stop.rag_failure_reason import RAGFailureReason
    from swiss_ai_hub.core.events.agent.control.stop.rag_failure_stop_event import RAGFailureStopEvent
    from swiss_ai_hub.core.events.agent.control.stop.rag_stop_event import RAGStopEvent
    from swiss_ai_hub.core.events.agent.control.stop.rag_success_stop_event import RAGSuccessStopEvent
    from swiss_ai_hub.core.events.agent.control.stop.refusal_reason import RefusalReason
    from swiss_ai_hub.core.events.agent.control.stop.refusal_stop_event import RefusalStopEvent
    from swiss_ai_hub.core.events.agent.control.stop.stop_event import StopEvent
    from swiss_ai_hub.core.events.agent.control.timeout.in_the_loop_timeout_event import InTheLoopTimeoutEvent
    from swiss_ai_hub.core.events.agent.control_and_display_event import ControlAndDisplayEvent
    from swiss_ai_hub.core.events.agent.conversation.complete_conversation_event import CompleteConversationEvent
    from swiss_ai_hub.core.events.agent.conversation.compose_context_event import ComposeContextEvent
    from swiss_ai_hub.core.events.agent.conversation.context_composed_event import ContextComposedEvent
    from swiss_ai_hub.core.events.agent.conversation.contextualize_conversation_event import (
        ContextualizeConversationEvent,
    )
    from swiss_ai_hub.core.events.agent.conversation.conversation_contextualized_event import (
        ConversationContextualizedEvent,
    )
    from swiss_ai_hub.core.events.agent.cost.cost_event import CostEvent
    from swiss_ai_hub.core.events.agent.cost.llm_cost_event import LLMCostEvent
    from swiss_ai_hub.core.events.agent.discovery.agent_class_discovery_response_event import (
        AgentClassDiscoveryResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.display.chunk_event import ChunkEvent
    from swiss_ai_hub.core.events.agent.display.conversation_title_event import ConversationTitleEvent
    from swiss_ai_hub.core.events.agent.display.display_event import DisplayEvent
    from swiss_ai_hub.core.events.agent.display.follow_up_questions_event import FollowUpQuestionsEvent
    from swiss_ai_hub.core.events.agent.display.notice_event import NoticeEvent
    from swiss_ai_hub.core.events.agent.display.notice_kind import NoticeKind
    from swiss_ai_hub.core.events.agent.display.notice_severity import NoticeSeverity
    from swiss_ai_hub.core.events.agent.display.thought_event import ThoughtEvent
    from swiss_ai_hub.core.events.agent.guard.agent_suitability_accept_event import AgentSuitabilityAcceptEvent
    from swiss_ai_hub.core.events.agent.guard.agent_suitability_reject_event import AgentSuitabilityRejectEvent
    from swiss_ai_hub.core.events.agent.guard.context_insufficient_reject_event import ContextInsufficientRejectEvent
    from swiss_ai_hub.core.events.agent.guard.context_sufficient_accept_event import ContextSufficientAcceptEvent
    from swiss_ai_hub.core.events.agent.guard.expert_reject_event import ExpertRejectEvent
    from swiss_ai_hub.core.events.agent.guard.few_shot_accept_event import FewShotAcceptEvent
    from swiss_ai_hub.core.events.agent.guard.few_shot_reject_event import FewShotRejectEvent
    from swiss_ai_hub.core.events.agent.guard.guard_accept_event import GuardAcceptEvent
    from swiss_ai_hub.core.events.agent.guard.guard_rejection_event import GuardRejectionEvent
    from swiss_ai_hub.core.events.agent.guard.sensitive_info_accept_event import SensitiveInfoAcceptEvent
    from swiss_ai_hub.core.events.agent.guard.sensitive_info_reject_event import SensitiveInfoRejectEvent
    from swiss_ai_hub.core.events.agent.hitl.human_in_the_loop import HumanInTheLoop
    from swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_chat import HumanInTheLoopChat
    from swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_confirmation import HumanInTheLoopConfirmation
    from swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_input import HumanInTheLoopInput
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_chat_request_event import (
        HumanInTheLoopChatRequestEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_choice_option import HumanInTheLoopChoiceOption
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_choice_question import (
        HumanInTheLoopChoiceQuestion,
    )
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_confirmation_request_event import (
        HumanInTheLoopConfirmationRequestEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_input_request_event import (
        HumanInTheLoopInputRequestEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_questions_request_event import (
        HumanInTheLoopQuestionsRequestEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_request_event import HumanInTheLoopRequestEvent
    from swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_chat_response_event import (
        HumanInTheLoopChatResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_confirmation_response_event import (
        HumanInTheLoopConfirmationResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_input_response_event import (
        HumanInTheLoopInputResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_response_event import (
        HumanInTheLoopResponseEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_chat_timeout_event import (
        HumanInTheLoopChatTimeoutEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_confirmation_timeout_event import (
        HumanInTheLoopConfirmationTimeoutEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_input_timeout_event import (
        HumanInTheLoopInputTimeoutEvent,
    )
    from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_timeout_event import HumanInTheLoopTimeoutEvent
    from swiss_ai_hub.core.events.agent.imap.drafted_reply_ref import DraftedReplyRef
    from swiss_ai_hub.core.events.agent.imap.mail_attachment_ref import MailAttachmentRef
    from swiss_ai_hub.core.events.agent.imap.mail_batch_classified_event import MailBatchClassifiedEvent
    from swiss_ai_hub.core.events.agent.imap.mail_batch_drafted_event import MailBatchDraftedEvent
    from swiss_ai_hub.core.events.agent.imap.mail_classification_ref import MailClassificationRef
    from swiss_ai_hub.core.events.agent.imap.mail_fetched_event import MailFetchedEvent
    from swiss_ai_hub.core.events.agent.imap.mail_message_ref import MailMessageRef
    from swiss_ai_hub.core.events.agent.imap.mail_moved_event import MailMovedEvent
    from swiss_ai_hub.core.events.agent.imap.unread_mail_listed_event import UnreadMailListedEvent
    from swiss_ai_hub.core.events.agent.imap.unread_mail_summary import UnreadMailSummary
    from swiss_ai_hub.core.events.agent.knowledge.knowledge_document_read_event import KnowledgeDocumentReadEvent
    from swiss_ai_hub.core.events.agent.knowledge.knowledge_searched_event import KnowledgeSearchedEvent
    from swiss_ai_hub.core.events.agent.knowledge.search_knowledge_event import SearchKnowledgeEvent
    from swiss_ai_hub.core.events.agent.memory.history.add_memory_to_chat_history_event import (
        AddMemoryToChatHistoryEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.history.add_organization_memory_to_chat_history_event import (
        AddOrganizationMemoryToChatHistoryEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.history.add_user_memory_to_chat_history_event import (
        AddUserMemoryToChatHistoryEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.recall.memory_recalled_event import MemoryRecalledEvent
    from swiss_ai_hub.core.events.agent.memory.recall.recall_memory_event import RecallMemoryEvent
    from swiss_ai_hub.core.events.agent.memory.request.memory_storage_requested_event import (
        MemoryStorageRequestedEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.request.store_user_memory_requested_event import (
        StoreUserMemoryRequestedEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.retrieve.base_retrieve_memory_event import BaseRetrieveMemoryEvent
    from swiss_ai_hub.core.events.agent.memory.retrieve.retrieve_organization_memory_event import (
        RetrieveOrganizationMemoryEvent,
    )
    from swiss_ai_hub.core.events.agent.memory.retrieve.retrieve_user_memory_event import RetrieveUserMemoryEvent
    from swiss_ai_hub.core.events.agent.memory.store.base_store_memory_event import BaseStoreMemoryEvent
    from swiss_ai_hub.core.events.agent.memory.store.store_organization_memory_event import StoreOrganizationMemoryEvent
    from swiss_ai_hub.core.events.agent.memory.store.store_user_memory_event import StoreUserMemoryEvent
    from swiss_ai_hub.core.events.agent.record_extraction.extract_records_event import ExtractRecordsEvent
    from swiss_ai_hub.core.events.agent.record_extraction.handed_back_table import HandedBackTable
    from swiss_ai_hub.core.events.agent.record_extraction.records_extracted_event import RecordsExtractedEvent
    from swiss_ai_hub.core.events.agent.router.route_options import RouteOptions
    from swiss_ai_hub.core.events.agent.router.router_event import RouterEvent
    from swiss_ai_hub.core.events.agent.sandbox.sandbox_file_displayed_event import SandboxFileDisplayedEvent
    from swiss_ai_hub.core.events.agent.self_awareness.meta_question_detected_event import MetaQuestionDetectedEvent
    from swiss_ai_hub.core.events.agent.self_awareness.not_a_meta_question_event import NotAMetaQuestionEvent
    from swiss_ai_hub.core.events.agent.semantic.agent.agent_event import AgentEvent
    from swiss_ai_hub.core.events.agent.semantic.chain.chain_event import ChainEvent
    from swiss_ai_hub.core.events.agent.semantic.embedding.embedding import Embedding
    from swiss_ai_hub.core.events.agent.semantic.embedding.embedding_event import EmbeddingEvent
    from swiss_ai_hub.core.events.agent.semantic.guard.guard_event import GuardEvent
    from swiss_ai_hub.core.events.agent.semantic.llm.llm_event import LLMEvent
    from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
    from swiss_ai_hub.core.events.agent.semantic.llm.message import AudioContent, ImageContent, Message, TextContent
    from swiss_ai_hub.core.events.agent.semantic.reranker.reranker_event import RerankerEvent
    from swiss_ai_hub.core.events.agent.semantic.retriever.retriever_event import RetrieverEvent
    from swiss_ai_hub.core.events.agent.semantic.semantic_event import SemanticEvent
    from swiss_ai_hub.core.events.agent.semantic.tool.tool_event import ToolEvent
    from swiss_ai_hub.core.events.agent.tool_loop.run_tool_loop_event import RunToolLoopEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_approval_choice import ToolApprovalChoice
    from swiss_ai_hub.core.events.agent.tool_loop.tool_approval_request_event import ToolApprovalRequestEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_approval_response_event import ToolApprovalResponseEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_call_approved_event import ToolCallApprovedEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_calls_decided_event import ToolCallsDecidedEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_definition import ToolDefinition
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_condensed_event import ToolLoopCondensedEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_finished_event import ToolLoopFinishedEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_iteration_event import ToolLoopIterationEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_mode import ToolLoopMode
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_state import ToolLoopState
    from swiss_ai_hub.core.events.agent.tool_loop.tool_loop_status_event import ToolLoopStatusEvent
    from swiss_ai_hub.core.events.agent.tool_loop.tool_result_event import ToolResultEvent
    from swiss_ai_hub.core.events.agent.user.chat_feature import ChatFeature
    from swiss_ai_hub.core.events.agent.user.inline_file import InlineFile
    from swiss_ai_hub.core.events.agent.user.inline_file_settings import InlineFileSettings
    from swiss_ai_hub.core.events.agent.user.inline_image_settings import InlineImageSettings
    from swiss_ai_hub.core.events.agent.user.knowledge_reference import KnowledgeReference
    from swiss_ai_hub.core.events.agent.user.response_schema import ResponseSchema
    from swiss_ai_hub.core.events.agent.user.response_schema_validator import ResponseSchemaValidator
    from swiss_ai_hub.core.events.agent.user.response_schema_violation import ResponseSchemaViolation
    from swiss_ai_hub.core.events.agent.user.stored_image import StoredImage
    from swiss_ai_hub.core.events.agent.user.user_message_event import UserMessageEvent
    from swiss_ai_hub.core.events.agent.user.user_uploaded_file import UserUploadedFile
    from swiss_ai_hub.core.events.agent.web_fetch.fetch_web_pages_event import FetchWebPagesEvent
    from swiss_ai_hub.core.events.agent.web_fetch.web_fetch_failure import WebFetchFailure
    from swiss_ai_hub.core.events.agent.web_fetch.web_fetch_failure_reason import WebFetchFailureReason
    from swiss_ai_hub.core.events.agent.web_fetch.web_pages_fetched_event import WebPagesFetchedEvent
    from swiss_ai_hub.core.events.agent.web_search.search_web_event import SearchWebEvent
    from swiss_ai_hub.core.events.agent.web_search.web_search_result import WebSearchResult
    from swiss_ai_hub.core.events.agent.web_search.web_searched_event import WebSearchedEvent

__all__ = [
    "DelegatedProgressEvent",
    "AgentDelegation",
    "AgentDelegationDeadline",
    "AgentInTheLoopTimeoutEvent",
    "BotInTheLoopTimeoutEvent",
    "HumanInTheLoopChatTimeoutEvent",
    "HumanInTheLoopConfirmationTimeoutEvent",
    "HumanInTheLoopInputTimeoutEvent",
    "HumanInTheLoopTimeoutEvent",
    "InTheLoopTimeoutEvent",
    "CompleteConversationEvent",
    "ComposeContextEvent",
    "ContextComposedEvent",
    "ContextualizeConversationEvent",
    "ConversationContextualizedEvent",
    "MemoryRecalledEvent",
    "RecallMemoryEvent",
    "AddMemoryToChatHistoryEvent",
    "AddOrganizationMemoryToChatHistoryEvent",
    "AddUserMemoryToChatHistoryEvent",
    "AgentClassDiscoveryResponseEvent",
    "AgentEvent",
    "AgentInTheLoop",
    "AgentInTheLoopExceptionEvent",
    "AgentInTheLoopRequestEvent",
    "AgentInTheLoopResponseEvent",
    "AgentSuitabilityAcceptEvent",
    "AgentSuitabilityRejectEvent",
    "AudioContent",
    "BaseRetrieveMemoryEvent",
    "BaseStoreMemoryEvent",
    "BotInTheLoop",
    "BotInTheLoopRequestEvent",
    "BotInTheLoopResponderInfo",
    "BotInTheLoopResponseEvent",
    "ChainEvent",
    "ChunkEvent",
    "ContextInsufficientRejectEvent",
    "ContextSufficientAcceptEvent",
    "ControlAndDisplayEvent",
    "ControlEvent",
    "AttachedFileEvent",
    "AttachedFileStatus",
    "AttachedFilesReadEvent",
    "ReadAttachedFilesEvent",
    "ConversationTitleEvent",
    "CostEvent",
    "CronStartEvent",
    "DisplayEvent",
    "Embedding",
    "EmbeddingEvent",
    "ExceptionEvent",
    "ExpertRejectEvent",
    "FewShotAcceptEvent",
    "FewShotRejectEvent",
    "FollowUpQuestionsEvent",
    "GuardAcceptEvent",
    "GuardEvent",
    "GuardRejectionEvent",
    "HumanInTheLoop",
    "HumanInTheLoopChat",
    "HumanInTheLoopChatRequestEvent",
    "HumanInTheLoopChatResponseEvent",
    "HumanInTheLoopChoiceOption",
    "HumanInTheLoopChoiceQuestion",
    "HumanInTheLoopQuestionsRequestEvent",
    "HumanInTheLoopConfirmation",
    "HumanInTheLoopConfirmationRequestEvent",
    "HumanInTheLoopConfirmationResponseEvent",
    "HumanInTheLoopInput",
    "HumanInTheLoopInputRequestEvent",
    "HumanInTheLoopInputResponseEvent",
    "HumanInTheLoopRequestEvent",
    "HumanInTheLoopResponseEvent",
    "ImageContent",
    "LLMCostEvent",
    "LLMEvent",
    "LLMStopEvent",
    "LanguageEvent",
    "LimitChatHistoryEvent",
    "DraftedReplyRef",
    "MailAttachmentRef",
    "MailBatchClassifiedEvent",
    "MailBatchDraftedEvent",
    "MailClassificationRef",
    "MailFetchedEvent",
    "MailMessageRef",
    "MailMovedEvent",
    "Message",
    "MetaQuestionDetectedEvent",
    "NotAMetaQuestionEvent",
    "NoticeEvent",
    "NoticeKind",
    "NoticeSeverity",
    "RAGFailureReason",
    "RefusalReason",
    "RefusalStopEvent",
    "RAGFailureStopEvent",
    "RAGStartEvent",
    "RAGStopEvent",
    "RAGSuccessStopEvent",
    "RerankerEvent",
    "RetrieveOrganizationMemoryEvent",
    "RetrieveUserMemoryEvent",
    "RetrieverEvent",
    "RouteOptions",
    "RouterEvent",
    "SemanticEvent",
    "SensitiveInfoAcceptEvent",
    "SensitiveInfoRejectEvent",
    "SlackConfig",
    "StandaloneQuestionCondenserEvent",
    "StartEvent",
    "StopEvent",
    "StoreOrganizationMemoryEvent",
    "StoreUserMemoryEvent",
    "StoreUserMemoryRequestedEvent",
    "MemoryStorageRequestedEvent",
    "TeamsConfig",
    "TextContent",
    "ThoughtEvent",
    "ToolEvent",
    "UnreadMailListedEvent",
    "UnreadMailSummary",
    "ChatFeature",
    "UserMessageEvent",
    "InlineFile",
    "InlineFileSettings",
    "InlineImageSettings",
    "StoredImage",
    "UserUploadedFile",
    "RunToolLoopEvent",
    "ToolApprovalChoice",
    "ToolApprovalRequestEvent",
    "ToolApprovalResponseEvent",
    "ToolCallApprovedEvent",
    "ToolCallsDecidedEvent",
    "ToolDefinition",
    "ToolLoopFinishedEvent",
    "ToolLoopIterationEvent",
    "ToolLoopMode",
    "ToolLoopState",
    "SandboxFileDisplayedEvent",
    "ToolLoopCondensedEvent",
    "ToolLoopStatusEvent",
    "ToolResultEvent",
    "KnowledgeReference",
    "ResponseSchema",
    "ResponseSchemaValidator",
    "ResponseSchemaViolation",
    "KnowledgeDocumentReadEvent",
    "KnowledgeSearchedEvent",
    "SearchKnowledgeEvent",
    "FetchWebPagesEvent",
    "WebFetchFailure",
    "WebFetchFailureReason",
    "WebPagesFetchedEvent",
    "SearchWebEvent",
    "WebSearchResult",
    "WebSearchedEvent",
    "ExtractRecordsEvent",
    "HandedBackTable",
    "RecordsExtractedEvent",
]

_LAZY_IMPORTS: dict[str, str] = {
    "DelegatedProgressEvent": "swiss_ai_hub.core.events.agent.aitl.progress.delegated_progress_event",
    "AgentDelegation": "swiss_ai_hub.core.events.agent.aitl.agent_delegation",
    "AgentDelegationDeadline": "swiss_ai_hub.core.events.agent.aitl.agent_delegation_deadline",
    "AgentInTheLoopTimeoutEvent": "swiss_ai_hub.core.events.agent.aitl.timeout.agent_in_the_loop_timeout_event",
    "BotInTheLoopTimeoutEvent": "swiss_ai_hub.core.events.agent.bitl.timeout.bot_in_the_loop_timeout_event",
    "HumanInTheLoopChatTimeoutEvent": "swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_chat_timeout_event",
    "HumanInTheLoopConfirmationTimeoutEvent": "swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_confirmation_timeout_event",
    "HumanInTheLoopInputTimeoutEvent": "swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_input_timeout_event",
    "HumanInTheLoopTimeoutEvent": "swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_timeout_event",
    "InTheLoopTimeoutEvent": "swiss_ai_hub.core.events.agent.control.timeout.in_the_loop_timeout_event",
    "CompleteConversationEvent": "swiss_ai_hub.core.events.agent.conversation.complete_conversation_event",
    "ComposeContextEvent": "swiss_ai_hub.core.events.agent.conversation.compose_context_event",
    "ContextComposedEvent": "swiss_ai_hub.core.events.agent.conversation.context_composed_event",
    "ContextualizeConversationEvent": "swiss_ai_hub.core.events.agent.conversation.contextualize_conversation_event",
    "ConversationContextualizedEvent": "swiss_ai_hub.core.events.agent.conversation.conversation_contextualized_event",
    "MemoryRecalledEvent": "swiss_ai_hub.core.events.agent.memory.recall.memory_recalled_event",
    "RecallMemoryEvent": "swiss_ai_hub.core.events.agent.memory.recall.recall_memory_event",
    "AddMemoryToChatHistoryEvent": "swiss_ai_hub.core.events.agent.memory.history.add_memory_to_chat_history_event",
    "AddOrganizationMemoryToChatHistoryEvent": "swiss_ai_hub.core.events.agent.memory.history.add_organization_memory_to_chat_history_event",
    "AddUserMemoryToChatHistoryEvent": "swiss_ai_hub.core.events.agent.memory.history.add_user_memory_to_chat_history_event",
    "AgentClassDiscoveryResponseEvent": "swiss_ai_hub.core.events.agent.discovery.agent_class_discovery_response_event",
    "AgentEvent": "swiss_ai_hub.core.events.agent.semantic.agent.agent_event",
    "AgentInTheLoop": "swiss_ai_hub.core.events.agent.aitl.agent_in_the_loop",
    "AgentInTheLoopExceptionEvent": "swiss_ai_hub.core.events.agent.aitl.exception.agent_in_the_loop_exception_event",
    "AgentInTheLoopRequestEvent": "swiss_ai_hub.core.events.agent.aitl.request.agent_in_the_loop_request_event",
    "AgentInTheLoopResponseEvent": "swiss_ai_hub.core.events.agent.aitl.response.agent_in_the_loop_response_event",
    "AgentSuitabilityAcceptEvent": "swiss_ai_hub.core.events.agent.guard.agent_suitability_accept_event",
    "AgentSuitabilityRejectEvent": "swiss_ai_hub.core.events.agent.guard.agent_suitability_reject_event",
    "AudioContent": "swiss_ai_hub.core.events.agent.semantic.llm.message",
    "BaseRetrieveMemoryEvent": "swiss_ai_hub.core.events.agent.memory.retrieve.base_retrieve_memory_event",
    "BaseStoreMemoryEvent": "swiss_ai_hub.core.events.agent.memory.store.base_store_memory_event",
    "BotInTheLoop": "swiss_ai_hub.core.events.agent.bitl.bot_in_the_loop",
    "BotInTheLoopRequestEvent": "swiss_ai_hub.core.events.agent.bitl.request.bot_in_the_loop_request_event",
    "BotInTheLoopResponderInfo": "swiss_ai_hub.core.events.agent.bitl.response.bot_in_the_loop_response_event",
    "BotInTheLoopResponseEvent": "swiss_ai_hub.core.events.agent.bitl.response.bot_in_the_loop_response_event",
    "ChainEvent": "swiss_ai_hub.core.events.agent.semantic.chain.chain_event",
    "ChunkEvent": "swiss_ai_hub.core.events.agent.display.chunk_event",
    "AttachedFileEvent": "swiss_ai_hub.core.events.agent.attached_file.attached_file_event",
    "AttachedFileStatus": "swiss_ai_hub.core.events.agent.attached_file.attached_file_status",
    "AttachedFilesReadEvent": "swiss_ai_hub.core.events.agent.attached_file.attached_files_read_event",
    "ReadAttachedFilesEvent": "swiss_ai_hub.core.events.agent.attached_file.read_attached_files_event",
    "ConversationTitleEvent": "swiss_ai_hub.core.events.agent.display.conversation_title_event",
    "ContextInsufficientRejectEvent": "swiss_ai_hub.core.events.agent.guard.context_insufficient_reject_event",
    "ContextSufficientAcceptEvent": "swiss_ai_hub.core.events.agent.guard.context_sufficient_accept_event",
    "ControlAndDisplayEvent": "swiss_ai_hub.core.events.agent.control_and_display_event",
    "ControlEvent": "swiss_ai_hub.core.events.agent.control.control_event",
    "CostEvent": "swiss_ai_hub.core.events.agent.cost.cost_event",
    "CronStartEvent": "swiss_ai_hub.core.events.agent.control.start.cron_start_event",
    "DisplayEvent": "swiss_ai_hub.core.events.agent.display.display_event",
    "Embedding": "swiss_ai_hub.core.events.agent.semantic.embedding.embedding",
    "EmbeddingEvent": "swiss_ai_hub.core.events.agent.semantic.embedding.embedding_event",
    "ExceptionEvent": "swiss_ai_hub.core.events.agent.control.exception.exception_event",
    "ExpertRejectEvent": "swiss_ai_hub.core.events.agent.guard.expert_reject_event",
    "FewShotAcceptEvent": "swiss_ai_hub.core.events.agent.guard.few_shot_accept_event",
    "FewShotRejectEvent": "swiss_ai_hub.core.events.agent.guard.few_shot_reject_event",
    "FollowUpQuestionsEvent": "swiss_ai_hub.core.events.agent.display.follow_up_questions_event",
    "NoticeEvent": "swiss_ai_hub.core.events.agent.display.notice_event",
    "NoticeKind": "swiss_ai_hub.core.events.agent.display.notice_kind",
    "NoticeSeverity": "swiss_ai_hub.core.events.agent.display.notice_severity",
    "GuardAcceptEvent": "swiss_ai_hub.core.events.agent.guard.guard_accept_event",
    "GuardEvent": "swiss_ai_hub.core.events.agent.semantic.guard.guard_event",
    "GuardRejectionEvent": "swiss_ai_hub.core.events.agent.guard.guard_rejection_event",
    "HumanInTheLoop": "swiss_ai_hub.core.events.agent.hitl.human_in_the_loop",
    "HumanInTheLoopChat": "swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_chat",
    "HumanInTheLoopChatRequestEvent": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_chat_request_event",
    "HumanInTheLoopChatResponseEvent": "swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_chat_response_event",
    "HumanInTheLoopChoiceOption": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_choice_option",
    "HumanInTheLoopChoiceQuestion": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_choice_question",
    "HumanInTheLoopQuestionsRequestEvent": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_questions_request_event",
    "HumanInTheLoopConfirmation": "swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_confirmation",
    "HumanInTheLoopConfirmationRequestEvent": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_confirmation_request_event",
    "HumanInTheLoopConfirmationResponseEvent": "swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_confirmation_response_event",
    "HumanInTheLoopInput": "swiss_ai_hub.core.events.agent.hitl.human_in_the_loop_input",
    "HumanInTheLoopInputRequestEvent": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_input_request_event",
    "HumanInTheLoopInputResponseEvent": "swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_input_response_event",
    "HumanInTheLoopRequestEvent": "swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_request_event",
    "HumanInTheLoopResponseEvent": "swiss_ai_hub.core.events.agent.hitl.response.human_in_the_loop_response_event",
    "ImageContent": "swiss_ai_hub.core.events.agent.semantic.llm.message",
    "LLMCostEvent": "swiss_ai_hub.core.events.agent.cost.llm_cost_event",
    "LLMEvent": "swiss_ai_hub.core.events.agent.semantic.llm.llm_event",
    "LLMStopEvent": "swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event",
    "LanguageEvent": "swiss_ai_hub.core.events.agent.common.language_event",
    "LimitChatHistoryEvent": "swiss_ai_hub.core.events.agent.common.limit_chat_history_event",
    "DraftedReplyRef": "swiss_ai_hub.core.events.agent.imap.drafted_reply_ref",
    "MailAttachmentRef": "swiss_ai_hub.core.events.agent.imap.mail_attachment_ref",
    "MailBatchClassifiedEvent": "swiss_ai_hub.core.events.agent.imap.mail_batch_classified_event",
    "MailBatchDraftedEvent": "swiss_ai_hub.core.events.agent.imap.mail_batch_drafted_event",
    "MailClassificationRef": "swiss_ai_hub.core.events.agent.imap.mail_classification_ref",
    "MailFetchedEvent": "swiss_ai_hub.core.events.agent.imap.mail_fetched_event",
    "MailMessageRef": "swiss_ai_hub.core.events.agent.imap.mail_message_ref",
    "MailMovedEvent": "swiss_ai_hub.core.events.agent.imap.mail_moved_event",
    "Message": "swiss_ai_hub.core.events.agent.semantic.llm.message",
    "MetaQuestionDetectedEvent": "swiss_ai_hub.core.events.agent.self_awareness.meta_question_detected_event",
    "NotAMetaQuestionEvent": "swiss_ai_hub.core.events.agent.self_awareness.not_a_meta_question_event",
    "RAGFailureReason": "swiss_ai_hub.core.events.agent.control.stop.rag_failure_reason",
    "RefusalReason": "swiss_ai_hub.core.events.agent.control.stop.refusal_reason",
    "RefusalStopEvent": "swiss_ai_hub.core.events.agent.control.stop.refusal_stop_event",
    "RAGFailureStopEvent": "swiss_ai_hub.core.events.agent.control.stop.rag_failure_stop_event",
    "RAGStartEvent": "swiss_ai_hub.core.events.agent.control.start.rag_start_event",
    "RAGStopEvent": "swiss_ai_hub.core.events.agent.control.stop.rag_stop_event",
    "RAGSuccessStopEvent": "swiss_ai_hub.core.events.agent.control.stop.rag_success_stop_event",
    "RerankerEvent": "swiss_ai_hub.core.events.agent.semantic.reranker.reranker_event",
    "RetrieveOrganizationMemoryEvent": "swiss_ai_hub.core.events.agent.memory.retrieve.retrieve_organization_memory_event",
    "RetrieveUserMemoryEvent": "swiss_ai_hub.core.events.agent.memory.retrieve.retrieve_user_memory_event",
    "RetrieverEvent": "swiss_ai_hub.core.events.agent.semantic.retriever.retriever_event",
    "RouteOptions": "swiss_ai_hub.core.events.agent.router.route_options",
    "RouterEvent": "swiss_ai_hub.core.events.agent.router.router_event",
    "SemanticEvent": "swiss_ai_hub.core.events.agent.semantic.semantic_event",
    "SensitiveInfoAcceptEvent": "swiss_ai_hub.core.events.agent.guard.sensitive_info_accept_event",
    "SensitiveInfoRejectEvent": "swiss_ai_hub.core.events.agent.guard.sensitive_info_reject_event",
    "SlackConfig": "swiss_ai_hub.core.events.agent.bitl.request.bot_in_the_loop_request_event",
    "StandaloneQuestionCondenserEvent": "swiss_ai_hub.core.events.agent.common.standalone_question_condenser_event",
    "StartEvent": "swiss_ai_hub.core.events.agent.control.start.start_event",
    "StopEvent": "swiss_ai_hub.core.events.agent.control.stop.stop_event",
    "StoreOrganizationMemoryEvent": "swiss_ai_hub.core.events.agent.memory.store.store_organization_memory_event",
    "StoreUserMemoryEvent": "swiss_ai_hub.core.events.agent.memory.store.store_user_memory_event",
    "StoreUserMemoryRequestedEvent": (
        "swiss_ai_hub.core.events.agent.memory.request.store_user_memory_requested_event"
    ),
    "MemoryStorageRequestedEvent": "swiss_ai_hub.core.events.agent.memory.request.memory_storage_requested_event",
    "TeamsConfig": "swiss_ai_hub.core.events.agent.bitl.request.bot_in_the_loop_request_event",
    "TextContent": "swiss_ai_hub.core.events.agent.semantic.llm.message",
    "ThoughtEvent": "swiss_ai_hub.core.events.agent.display.thought_event",
    "ToolEvent": "swiss_ai_hub.core.events.agent.semantic.tool.tool_event",
    "UnreadMailListedEvent": "swiss_ai_hub.core.events.agent.imap.unread_mail_listed_event",
    "UnreadMailSummary": "swiss_ai_hub.core.events.agent.imap.unread_mail_summary",
    "ChatFeature": "swiss_ai_hub.core.events.agent.user.chat_feature",
    "UserMessageEvent": "swiss_ai_hub.core.events.agent.user.user_message_event",
    "InlineFile": "swiss_ai_hub.core.events.agent.user.inline_file",
    "InlineFileSettings": "swiss_ai_hub.core.events.agent.user.inline_file_settings",
    "InlineImageSettings": "swiss_ai_hub.core.events.agent.user.inline_image_settings",
    "StoredImage": "swiss_ai_hub.core.events.agent.user.stored_image",
    "UserUploadedFile": "swiss_ai_hub.core.events.agent.user.user_uploaded_file",
    "RunToolLoopEvent": "swiss_ai_hub.core.events.agent.tool_loop.run_tool_loop_event",
    "ToolApprovalChoice": "swiss_ai_hub.core.events.agent.tool_loop.tool_approval_choice",
    "ToolApprovalRequestEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_approval_request_event",
    "ToolApprovalResponseEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_approval_response_event",
    "ToolCallApprovedEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_call_approved_event",
    "ToolCallsDecidedEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_calls_decided_event",
    "ToolDefinition": "swiss_ai_hub.core.events.agent.tool_loop.tool_definition",
    "ToolLoopFinishedEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_finished_event",
    "ToolLoopIterationEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_iteration_event",
    "ToolLoopMode": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_mode",
    "SandboxFileDisplayedEvent": "swiss_ai_hub.core.events.agent.sandbox.sandbox_file_displayed_event",
    "ToolLoopCondensedEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_condensed_event",
    "ToolLoopStatusEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_status_event",
    "ToolLoopState": "swiss_ai_hub.core.events.agent.tool_loop.tool_loop_state",
    "ToolResultEvent": "swiss_ai_hub.core.events.agent.tool_loop.tool_result_event",
    "KnowledgeReference": "swiss_ai_hub.core.events.agent.user.knowledge_reference",
    "ResponseSchema": "swiss_ai_hub.core.events.agent.user.response_schema",
    "ResponseSchemaValidator": "swiss_ai_hub.core.events.agent.user.response_schema_validator",
    "ResponseSchemaViolation": "swiss_ai_hub.core.events.agent.user.response_schema_violation",
    "KnowledgeDocumentReadEvent": "swiss_ai_hub.core.events.agent.knowledge.knowledge_document_read_event",
    "KnowledgeSearchedEvent": "swiss_ai_hub.core.events.agent.knowledge.knowledge_searched_event",
    "SearchKnowledgeEvent": "swiss_ai_hub.core.events.agent.knowledge.search_knowledge_event",
    "FetchWebPagesEvent": "swiss_ai_hub.core.events.agent.web_fetch.fetch_web_pages_event",
    "WebFetchFailure": "swiss_ai_hub.core.events.agent.web_fetch.web_fetch_failure",
    "WebFetchFailureReason": "swiss_ai_hub.core.events.agent.web_fetch.web_fetch_failure_reason",
    "WebPagesFetchedEvent": "swiss_ai_hub.core.events.agent.web_fetch.web_pages_fetched_event",
    "SearchWebEvent": "swiss_ai_hub.core.events.agent.web_search.search_web_event",
    "WebSearchResult": "swiss_ai_hub.core.events.agent.web_search.web_search_result",
    "WebSearchedEvent": "swiss_ai_hub.core.events.agent.web_search.web_searched_event",
    "ExtractRecordsEvent": "swiss_ai_hub.core.events.agent.record_extraction.extract_records_event",
    "HandedBackTable": "swiss_ai_hub.core.events.agent.record_extraction.handed_back_table",
    "RecordsExtractedEvent": "swiss_ai_hub.core.events.agent.record_extraction.records_extracted_event",
}


def __getattr__(name: str) -> object:
    if name in _LAZY_IMPORTS:
        import importlib

        module = importlib.import_module(_LAZY_IMPORTS[name])
        value = getattr(module, name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
