from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
    from swiss_ai_hub.core.infrastructure.api.startup_tenant_settings import StartupTenantSettings
    from swiss_ai_hub.core.infrastructure.api.tenant_default_access_settings import TenantDefaultAccessSettings
    from swiss_ai_hub.core.infrastructure.api.user_signup_settings import UserSignupSettings
    from swiss_ai_hub.core.infrastructure.azure_cognitive_services.azure_document_intelligence_settings import (
        AzureDocumentIntelligenceSettings,
    )
    from swiss_ai_hub.core.infrastructure.azure_data_lake.azure_data_lake_settings import AzureDataLakeSettings
    from swiss_ai_hub.core.infrastructure.document_ingestion_pipeline.document_ingestion_pipeline_settings import (
        DocumentIngestionPipelineSettings,
    )
    from swiss_ai_hub.core.infrastructure.encryption.config_encryption_settings import ConfigEncryptionSettings
    from swiss_ai_hub.core.infrastructure.jira.jira_settings import JiraSettings
    from swiss_ai_hub.core.infrastructure.langfuse.langfuse_provisioner import LangfuseProvisioner
    from swiss_ai_hub.core.infrastructure.langfuse.langfuse_settings import LangfuseSettings
    from swiss_ai_hub.core.infrastructure.litellm.hosting_location import HostingLocation
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_credentials import LiteLLMCredentials
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_customer_service import LiteLLMCustomerService
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_proxy_settings import LiteLLMProxySettings
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_reconciliation_report import LiteLLMReconciliationReport
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_service import LiteLLMService
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_admin_service import LiteLLMUserAdminService
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_limits import LiteLLMUserLimits
    from swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_reconciler import LiteLLMUserReconciler
    from swiss_ai_hub.core.infrastructure.litellm.model_capability import ModelCapability
    from swiss_ai_hub.core.infrastructure.litellm.model_requirements import ModelRequirements
    from swiss_ai_hub.core.infrastructure.logging.logger import enable_logging
    from swiss_ai_hub.core.infrastructure.mem0.mem0_settings import Mem0Settings
    from swiss_ai_hub.core.infrastructure.mem0.memory_not_found_error import MemoryNotFoundError
    from swiss_ai_hub.core.infrastructure.mem0.types.memory import Memory
    from swiss_ai_hub.core.infrastructure.mem0.types.memory_relation import MemoryRelation
    from swiss_ai_hub.core.infrastructure.milvus.milvus_settings import MilvusSettings
    from swiss_ai_hub.core.infrastructure.milvus.use_milvus import use_milvus
    from swiss_ai_hub.core.infrastructure.milvus.use_optional_milvus import use_optional_milvus
    from swiss_ai_hub.core.infrastructure.milvus.use_vector_store_factory import use_vector_store_factory
    from swiss_ai_hub.core.infrastructure.mineru.mineru_settings import MineruSettings
    from swiss_ai_hub.core.infrastructure.mongo.mongo_connection_registry import MongoConnectionRegistry
    from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
    from swiss_ai_hub.core.infrastructure.nats.nats_settings import NatsSettings
    from swiss_ai_hub.core.infrastructure.notification.notification_settings import NotificationSettings
    from swiss_ai_hub.core.infrastructure.open_terminal.conversation_attachments import ConversationAttachments
    from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_client import OpenTerminalClient
    from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error import OpenTerminalError
    from swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_settings import OpenTerminalSettings
    from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copies import SandboxCopies
    from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_outcome import SandboxCopyOutcome
    from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_disk_space import SandboxDiskSpace
    from swiss_ai_hub.core.infrastructure.open_terminal.sandbox_home_path import SandboxHomePath
    from swiss_ai_hub.core.infrastructure.opentelemetry.aihub_instrumentor import AihubInstrumentor
    from swiss_ai_hub.core.infrastructure.opentelemetry.fastapi_instrumentation_service import (
        FastApiInstrumentationService,
    )
    from swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings import OpenTelemetrySettings
    from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.no_trace import no_trace
    from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
    from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.smart_tracer import get_tracer
    from swiss_ai_hub.core.infrastructure.openwebui.access_grant import AccessGrant
    from swiss_ai_hub.core.infrastructure.openwebui.online_agent import OnlineAgent
    from swiss_ai_hub.core.infrastructure.openwebui.openwebui_client import OpenWebuiClient
    from swiss_ai_hub.core.infrastructure.openwebui.openwebui_provisioner import OpenWebuiProvisioner
    from swiss_ai_hub.core.infrastructure.openwebui.openwebui_settings import OpenWebuiSettings
    from swiss_ai_hub.core.infrastructure.openwebui.openwebui_token_service import OpenWebuiTokenService
    from swiss_ai_hub.core.infrastructure.parsing.parsing_settings import ParsingSettings
    from swiss_ai_hub.core.infrastructure.playwright.playwright_settings import PlaywrightSettings
    from swiss_ai_hub.core.infrastructure.presidio_analyzer.analyzer_span import AnalyzerSpan
    from swiss_ai_hub.core.infrastructure.presidio_analyzer.presidio_analyzer_client import PresidioAnalyzerClient
    from swiss_ai_hub.core.infrastructure.presidio_analyzer.presidio_analyzer_settings import PresidioAnalyzerSettings
    from swiss_ai_hub.core.infrastructure.rclone.rclone_pipeline_settings import RclonePipelineSettings
    from swiss_ai_hub.core.infrastructure.redis.redis_settings import RedisSettings
    from swiss_ai_hub.core.infrastructure.redis.use_redis import use_redis
    from swiss_ai_hub.core.infrastructure.s3.s3_bucket_provisioner import S3BucketProvisioner
    from swiss_ai_hub.core.infrastructure.s3.s3_storage_settings import S3StorageSettings
    from swiss_ai_hub.core.infrastructure.s3.use_s3 import (
        create_s3_client,
        create_s3_filesystem,
        use_s3,
        use_s3_service,
    )
    from swiss_ai_hub.core.infrastructure.searxng.searxng_answer import SearxngAnswer
    from swiss_ai_hub.core.infrastructure.searxng.searxng_client import SearxngClient
    from swiss_ai_hub.core.infrastructure.searxng.searxng_engine import SearxngEngine
    from swiss_ai_hub.core.infrastructure.searxng.searxng_language import SearxngLanguage
    from swiss_ai_hub.core.infrastructure.searxng.searxng_result import SearxngResult
    from swiss_ai_hub.core.infrastructure.searxng.searxng_safe_search import SearxngSafeSearch
    from swiss_ai_hub.core.infrastructure.searxng.searxng_settings import SearxngSettings
    from swiss_ai_hub.core.infrastructure.searxng.searxng_time_range import SearxngTimeRange
    from swiss_ai_hub.core.infrastructure.sharepoint.share_point_settings import SharePointSettings
    from swiss_ai_hub.core.infrastructure.staan.staan_client import StaanClient
    from swiss_ai_hub.core.infrastructure.staan.staan_market import StaanMarket
    from swiss_ai_hub.core.infrastructure.staan.staan_result import StaanResult
    from swiss_ai_hub.core.infrastructure.staan.staan_settings import StaanSettings
    from swiss_ai_hub.core.infrastructure.staan.staan_unavailable_error import StaanUnavailableError
    from swiss_ai_hub.core.infrastructure.structured_pipeline.structured_pipeline_settings import (
        StructuredPipelineSettings,
    )

__all__ = [
    "JiraSettings",
    "SharePointSettings",
    "StructuredPipelineSettings",
    "OpenTelemetrySettings",
    "MemoryRelation",
    "Memory",
    "Mem0Settings",
    "MemoryNotFoundError",
    "AzureDocumentIntelligenceSettings",
    "AzureDataLakeSettings",
    "AccessGrant",
    "AIHubSettings",
    "AihubInstrumentor",
    "FastApiInstrumentationService",
    "StartupTenantSettings",
    "TenantDefaultAccessSettings",
    "LangfuseProvisioner",
    "LangfuseSettings",
    "LiteLLMCredentials",
    "LiteLLMCustomerService",
    "LiteLLMProxySettings",
    "LiteLLMService",
    "LiteLLMReconciliationReport",
    "LiteLLMUserAdminService",
    "LiteLLMUserLimits",
    "LiteLLMUserReconciler",
    "HostingLocation",
    "ModelCapability",
    "ModelRequirements",
    "MilvusSettings",
    "MineruSettings",
    "ConversationAttachments",
    "OpenTerminalClient",
    "OpenTerminalError",
    "OpenTerminalSettings",
    "AnalyzerSpan",
    "PresidioAnalyzerClient",
    "PresidioAnalyzerSettings",
    "SandboxCopies",
    "SandboxCopyOutcome",
    "SandboxDiskSpace",
    "SandboxHomePath",
    "PlaywrightSettings",
    "SearxngClient",
    "SearxngLanguage",
    "SearxngAnswer",
    "SearxngEngine",
    "SearxngResult",
    "SearxngSafeSearch",
    "SearxngSettings",
    "SearxngTimeRange",
    "StaanClient",
    "StaanMarket",
    "StaanResult",
    "StaanSettings",
    "StaanUnavailableError",
    "MongoConnectionRegistry",
    "MongoSettings",
    "NatsSettings",
    "NotificationSettings",
    "OnlineAgent",
    "OpenWebuiClient",
    "OpenWebuiProvisioner",
    "OpenWebuiSettings",
    "OpenWebuiTokenService",
    "ParsingSettings",
    "RclonePipelineSettings",
    "RedisSettings",
    "ConfigEncryptionSettings",
    "DocumentIngestionPipelineSettings",
    "S3BucketProvisioner",
    "S3StorageSettings",
    "UserSignupSettings",
    "create_s3_client",
    "create_s3_filesystem",
    "enable_logging",
    "get_tracer",
    "no_trace",
    "trace_fn",
    "use_milvus",
    "use_optional_milvus",
    "use_redis",
    "use_s3",
    "use_s3_service",
    "use_vector_store_factory",
]

_LAZY_IMPORTS = {
    "JiraSettings": "swiss_ai_hub.core.infrastructure.jira.jira_settings",
    "SharePointSettings": "swiss_ai_hub.core.infrastructure.sharepoint.share_point_settings",
    "StructuredPipelineSettings": "swiss_ai_hub.core.infrastructure.structured_pipeline.structured_pipeline_settings",
    "OpenTelemetrySettings": "swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings",
    "MemoryRelation": "swiss_ai_hub.core.infrastructure.mem0.types.memory_relation",
    "Memory": "swiss_ai_hub.core.infrastructure.mem0.types.memory",
    "Mem0Settings": "swiss_ai_hub.core.infrastructure.mem0.mem0_settings",
    "MemoryNotFoundError": "swiss_ai_hub.core.infrastructure.mem0.memory_not_found_error",
    "AzureDocumentIntelligenceSettings": "swiss_ai_hub.core.infrastructure.azure_cognitive_services.azure_document_intelligence_settings",
    "AzureDataLakeSettings": "swiss_ai_hub.core.infrastructure.azure_data_lake.azure_data_lake_settings",
    "AccessGrant": "swiss_ai_hub.core.infrastructure.openwebui.access_grant",
    "AIHubSettings": "swiss_ai_hub.core.infrastructure.api.ai_hub_settings",
    "AihubInstrumentor": "swiss_ai_hub.core.infrastructure.opentelemetry.aihub_instrumentor",
    "FastApiInstrumentationService": "swiss_ai_hub.core.infrastructure.opentelemetry.fastapi_instrumentation_service",
    "StartupTenantSettings": "swiss_ai_hub.core.infrastructure.api.startup_tenant_settings",
    "TenantDefaultAccessSettings": "swiss_ai_hub.core.infrastructure.api.tenant_default_access_settings",
    "LangfuseProvisioner": "swiss_ai_hub.core.infrastructure.langfuse.langfuse_provisioner",
    "LangfuseSettings": "swiss_ai_hub.core.infrastructure.langfuse.langfuse_settings",
    "LiteLLMCredentials": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_credentials",
    "LiteLLMCustomerService": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_customer_service",
    "LiteLLMProxySettings": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_proxy_settings",
    "LiteLLMService": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_service",
    "LiteLLMReconciliationReport": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_reconciliation_report",
    "LiteLLMUserAdminService": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_admin_service",
    "LiteLLMUserLimits": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_limits",
    "LiteLLMUserReconciler": "swiss_ai_hub.core.infrastructure.litellm.lite_llm_user_reconciler",
    "HostingLocation": "swiss_ai_hub.core.infrastructure.litellm.hosting_location",
    "ModelCapability": "swiss_ai_hub.core.infrastructure.litellm.model_capability",
    "ModelRequirements": "swiss_ai_hub.core.infrastructure.litellm.model_requirements",
    "MilvusSettings": "swiss_ai_hub.core.infrastructure.milvus.milvus_settings",
    "MineruSettings": "swiss_ai_hub.core.infrastructure.mineru.mineru_settings",
    "ConversationAttachments": "swiss_ai_hub.core.infrastructure.open_terminal.conversation_attachments",
    "OpenTerminalClient": "swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_client",
    "OpenTerminalError": "swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_error",
    "OpenTerminalSettings": "swiss_ai_hub.core.infrastructure.open_terminal.open_terminal_settings",
    "AnalyzerSpan": "swiss_ai_hub.core.infrastructure.presidio_analyzer.analyzer_span",
    "PresidioAnalyzerClient": "swiss_ai_hub.core.infrastructure.presidio_analyzer.presidio_analyzer_client",
    "PresidioAnalyzerSettings": "swiss_ai_hub.core.infrastructure.presidio_analyzer.presidio_analyzer_settings",
    "SandboxCopies": "swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copies",
    "SandboxCopyOutcome": "swiss_ai_hub.core.infrastructure.open_terminal.sandbox_copy_outcome",
    "SandboxDiskSpace": "swiss_ai_hub.core.infrastructure.open_terminal.sandbox_disk_space",
    "SandboxHomePath": "swiss_ai_hub.core.infrastructure.open_terminal.sandbox_home_path",
    "PlaywrightSettings": "swiss_ai_hub.core.infrastructure.playwright.playwright_settings",
    "SearxngClient": "swiss_ai_hub.core.infrastructure.searxng.searxng_client",
    "SearxngLanguage": "swiss_ai_hub.core.infrastructure.searxng.searxng_language",
    "SearxngAnswer": "swiss_ai_hub.core.infrastructure.searxng.searxng_answer",
    "SearxngEngine": "swiss_ai_hub.core.infrastructure.searxng.searxng_engine",
    "SearxngResult": "swiss_ai_hub.core.infrastructure.searxng.searxng_result",
    "SearxngSafeSearch": "swiss_ai_hub.core.infrastructure.searxng.searxng_safe_search",
    "SearxngSettings": "swiss_ai_hub.core.infrastructure.searxng.searxng_settings",
    "SearxngTimeRange": "swiss_ai_hub.core.infrastructure.searxng.searxng_time_range",
    "StaanClient": "swiss_ai_hub.core.infrastructure.staan.staan_client",
    "StaanMarket": "swiss_ai_hub.core.infrastructure.staan.staan_market",
    "StaanResult": "swiss_ai_hub.core.infrastructure.staan.staan_result",
    "StaanSettings": "swiss_ai_hub.core.infrastructure.staan.staan_settings",
    "StaanUnavailableError": "swiss_ai_hub.core.infrastructure.staan.staan_unavailable_error",
    "MongoConnectionRegistry": "swiss_ai_hub.core.infrastructure.mongo.mongo_connection_registry",
    "MongoSettings": "swiss_ai_hub.core.infrastructure.mongo.mongo_settings",
    "NatsSettings": "swiss_ai_hub.core.infrastructure.nats.nats_settings",
    "NotificationSettings": "swiss_ai_hub.core.infrastructure.notification.notification_settings",
    "OnlineAgent": "swiss_ai_hub.core.infrastructure.openwebui.online_agent",
    "OpenWebuiClient": "swiss_ai_hub.core.infrastructure.openwebui.openwebui_client",
    "OpenWebuiProvisioner": "swiss_ai_hub.core.infrastructure.openwebui.openwebui_provisioner",
    "OpenWebuiSettings": "swiss_ai_hub.core.infrastructure.openwebui.openwebui_settings",
    "OpenWebuiTokenService": "swiss_ai_hub.core.infrastructure.openwebui.openwebui_token_service",
    "ParsingSettings": "swiss_ai_hub.core.infrastructure.parsing.parsing_settings",
    "RclonePipelineSettings": "swiss_ai_hub.core.infrastructure.rclone.rclone_pipeline_settings",
    "RedisSettings": "swiss_ai_hub.core.infrastructure.redis.redis_settings",
    "ConfigEncryptionSettings": "swiss_ai_hub.core.infrastructure.encryption.config_encryption_settings",
    "DocumentIngestionPipelineSettings": "swiss_ai_hub.core.infrastructure.document_ingestion_pipeline.document_ingestion_pipeline_settings",
    "S3BucketProvisioner": "swiss_ai_hub.core.infrastructure.s3.s3_bucket_provisioner",
    "S3StorageSettings": "swiss_ai_hub.core.infrastructure.s3.s3_storage_settings",
    "UserSignupSettings": "swiss_ai_hub.core.infrastructure.api.user_signup_settings",
    "create_s3_client": "swiss_ai_hub.core.infrastructure.s3.use_s3",
    "create_s3_filesystem": "swiss_ai_hub.core.infrastructure.s3.use_s3",
    "enable_logging": "swiss_ai_hub.core.infrastructure.logging.logger",
    "get_tracer": "swiss_ai_hub.core.infrastructure.opentelemetry.tracing.smart_tracer",
    "no_trace": "swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.no_trace",
    "trace_fn": "swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn",
    "use_milvus": "swiss_ai_hub.core.infrastructure.milvus.use_milvus",
    "use_optional_milvus": "swiss_ai_hub.core.infrastructure.milvus.use_optional_milvus",
    "use_redis": "swiss_ai_hub.core.infrastructure.redis.use_redis",
    "use_s3": "swiss_ai_hub.core.infrastructure.s3.use_s3",
    "use_s3_service": "swiss_ai_hub.core.infrastructure.s3.use_s3",
    "use_vector_store_factory": "swiss_ai_hub.core.infrastructure.milvus.use_vector_store_factory",
}


def __getattr__(name: str):
    if name in _LAZY_IMPORTS:
        from importlib import import_module

        value = getattr(import_module(_LAZY_IMPORTS[name]), name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
