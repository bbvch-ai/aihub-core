from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.persistence.access.access_change_hook import AccessChangeHook
    from swiss_ai_hub.core.persistence.access.default_tenant_agent_grant import DefaultTenantAgentGrant
    from swiss_ai_hub.core.persistence.access.entities.bearer_token import BearerToken
    from swiss_ai_hub.core.persistence.access.entities.role_entity import (
        RoleEntity,
        UsageLimit,
    )
    from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
    from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
    from swiss_ai_hub.core.persistence.agents.agent_class_entity import AgentClassEntity
    from swiss_ai_hub.core.persistence.agents.agent_config_change_hook import AgentConfigChangeHook
    from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
    from swiss_ai_hub.core.persistence.agents.agent_instance_config_summary import AgentInstanceConfigSummary
    from swiss_ai_hub.core.persistence.agents.agent_instance_summary import AgentInstanceSummary
    from swiss_ai_hub.core.persistence.beanie_initializer import BeanieInitializer
    from swiss_ai_hub.core.persistence.branding.branding_image_entity import BrandingImageEntity
    from swiss_ai_hub.core.persistence.branding.branding_image_slot import BrandingImageSlot
    from swiss_ai_hub.core.persistence.branding.tenant_branding_entity import TenantBrandingEntity
    from swiss_ai_hub.core.persistence.branding.tenant_branding_values import TenantBrandingValues
    from swiss_ai_hub.core.persistence.discovery.discovery_round_entity import DiscoveryRoundEntity
    from swiss_ai_hub.core.persistence.form.config_specs_entity import ConfigSpecsEntity
    from swiss_ai_hub.core.persistence.i18n.locale_string_entity import LocaleStringEntity
    from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import (
        PersistedAgentEventEntity,
        Resolution,
        TimeRange,
    )
    from swiss_ai_hub.core.persistence.messaging.entities.persisted_process_event_entity import (
        PersistedProcessEventEntity,
    )
    from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import (
        AgentInstanceRef,
        ThreadEntity,
        User,
    )
    from swiss_ai_hub.core.persistence.messaging.entities.types.event_bucket import EventBucket
    from swiss_ai_hub.core.persistence.messaging.entities.types.llm_spend import LLMSpend
    from swiss_ai_hub.core.persistence.notification.notification_entity import NotificationEntity
    from swiss_ai_hub.core.persistence.openwebui.openwebui_account_entity import OpenWebuiAccountEntity
    from swiss_ai_hub.core.persistence.openwebui.openwebui_knowledge_entry_entity import OpenWebuiKnowledgeEntryEntity
    from swiss_ai_hub.core.persistence.process.process_class_entity import (
        AgentInSpecsEntity,
        HumanInSpecsEntity,
        ProcessClassEntity,
        ProgramInSpecsEntity,
    )
    from swiss_ai_hub.core.persistence.process.process_config_entity_document import ProcessConfigEntityDocument
    from swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity import BucketEntity
    from swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor import Ingestor
    from swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor_entity import IngestorEntity
    from swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor_type import IngestorType
    from swiss_ai_hub.core.persistence.rag.datalake.entities.namespace_entity import NamespaceEntity
    from swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline import SourcePipeline
    from swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline_entity import SourcePipelineEntity
    from swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline_type import SourcePipelineType
    from swiss_ai_hub.core.persistence.rag.datalake.knowledge_change_hook import KnowledgeChangeHook
    from swiss_ai_hub.core.persistence.rag.documents.entities.ref_doc import RefDoc
    from swiss_ai_hub.core.persistence.rag.documents.stores.docstore import create_mongo_document_store
    from swiss_ai_hub.core.persistence.rag.vectors import VectorStoreFactory
    from swiss_ai_hub.core.persistence.rag.vectors.node_metadata import (
        CREATED_AT,
        DOCUMENT_CLASSIFICATION_VERSION,
        DOCUMENT_ID,
        DOCUMENT_NORMALIZER_VERSION,
        DOCUMENT_STORE_NAME,
        DOCUMENT_TITLE,
        DOCUMENT_TYPE,
        DOCUMENT_TYPE_VERSION,
        DOCUMENT_TYPES,
        H1,
        H2,
        H3,
        H4,
        H5,
        H6,
        HASH,
        INDEX,
        INSERTED_AT,
        IS_INGESTED,
        LANGUAGE,
        NAMESPACE,
        NODE_CONTENT_TYPE,
        NODE_CONTENT_TYPE_FIGURE,
        NODE_CONTENT_TYPE_TEXT,
        NODE_TYPE_CONTENT,
        NODE_TYPE_SUMMARY,
        PAGE,
        REFERENCE_NAME,
        REFERENCE_URL,
        SECTION_END_LINE,
        SECTION_START_LINE,
        SOURCE,
        SOURCE_ORIGIN,
        TYPE,
        UPDATED_AT,
        VERSION,
        NodeTypeValue,
    )
    from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_partition_manager import (
        get_partition_name_for_namespace,
    )
    from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_partition_state import MilvusPartitionState
    from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_config import MilvusVectorStoreConfig
    from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_factory import (
        MilvusIndexType,
        create_milvus_vector_store,
    )
    from swiss_ai_hub.core.persistence.rag.vectors.stores.partition_aware_milvus_vector_store import (
        PartitionAwareMilvusVectorStore,
    )
    from swiss_ai_hub.core.persistence.rag.vectors.stores.stored_node_key import StoredNodeKey
    from swiss_ai_hub.core.persistence.scheduling.schedule_actor import ScheduleActor
    from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
    from swiss_ai_hub.core.persistence.scheduling.schedule_entity import ScheduleEntity
    from swiss_ai_hub.core.persistence.scheduling.schedule_kind import ScheduleKind
    from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome
    from swiss_ai_hub.core.persistence.user.user_dashboard_entity import UserDashboardEntity
    from swiss_ai_hub.core.persistence.utils import str_to_object_id

__all__ = [
    "AccessChangeHook",
    "AgentClassEntity",
    "AgentConfigChangeHook",
    "KnowledgeChangeHook",
    "AgentConfigEntityDocument",
    "AgentInstanceConfigSummary",
    "AgentInstanceSummary",
    "BeanieInitializer",
    "BrandingImageEntity",
    "BrandingImageSlot",
    "TenantBrandingEntity",
    "TenantBrandingValues",
    "AgentInSpecsEntity",
    "AgentInstanceRef",
    "BearerToken",
    "BucketEntity",
    "ConfigSpecsEntity",
    "CREATED_AT",
    "DefaultTenantAgentGrant",
    "DiscoveryRoundEntity",
    "DOCUMENT_ID",
    "DOCUMENT_STORE_NAME",
    "DOCUMENT_TITLE",
    "EventBucket",
    "LLMSpend",
    "H1",
    "H2",
    "H3",
    "H4",
    "H5",
    "H6",
    "HASH",
    "HumanInSpecsEntity",
    "INDEX",
    "Ingestor",
    "IngestorEntity",
    "IngestorType",
    "SourcePipeline",
    "SourcePipelineEntity",
    "SourcePipelineType",
    "INSERTED_AT",
    "IS_INGESTED",
    "DOCUMENT_CLASSIFICATION_VERSION",
    "DOCUMENT_NORMALIZER_VERSION",
    "DOCUMENT_TYPE",
    "DOCUMENT_TYPES",
    "DOCUMENT_TYPE_VERSION",
    "LANGUAGE",
    "LocaleStringEntity",
    "MilvusIndexType",
    "MilvusPartitionState",
    "MilvusVectorStoreConfig",
    "PartitionAwareMilvusVectorStore",
    "StoredNodeKey",
    "NAMESPACE",
    "NODE_CONTENT_TYPE",
    "NODE_CONTENT_TYPE_FIGURE",
    "NODE_CONTENT_TYPE_TEXT",
    "NODE_TYPE_CONTENT",
    "NODE_TYPE_SUMMARY",
    "NamespaceEntity",
    "NodeTypeValue",
    "NotificationEntity",
    "PAGE",
    "PersistedAgentEventEntity",
    "PersistedProcessEventEntity",
    "ProcessClassEntity",
    "ProcessConfigEntityDocument",
    "ProgramInSpecsEntity",
    "REFERENCE_NAME",
    "REFERENCE_URL",
    "RefDoc",
    "Resolution",
    "RoleEntity",
    "SECTION_END_LINE",
    "SECTION_START_LINE",
    "SOURCE",
    "SOURCE_ORIGIN",
    "TYPE",
    "TenantMetadataEntity",
    "ScheduleActor",
    "ScheduleBlockReason",
    "ScheduleEntity",
    "ScheduleKind",
    "ScheduleRunOutcome",
    "ThreadEntity",
    "TimeRange",
    "UPDATED_AT",
    "UsageLimit",
    "User",
    "OpenWebuiAccountEntity",
    "OpenWebuiKnowledgeEntryEntity",
    "UserDashboardEntity",
    "UserTenantRoleEntity",
    "VERSION",
    "VectorStoreFactory",
    "create_milvus_vector_store",
    "create_mongo_document_store",
    "get_partition_name_for_namespace",
    "str_to_object_id",
]

_LAZY_IMPORTS = {
    "AccessChangeHook": "swiss_ai_hub.core.persistence.access.access_change_hook",
    "AgentClassEntity": "swiss_ai_hub.core.persistence.agents.agent_class_entity",
    "AgentConfigChangeHook": "swiss_ai_hub.core.persistence.agents.agent_config_change_hook",
    "KnowledgeChangeHook": "swiss_ai_hub.core.persistence.rag.datalake.knowledge_change_hook",
    "AgentConfigEntityDocument": "swiss_ai_hub.core.persistence.agents.agent_config_entity_document",
    "AgentInstanceConfigSummary": "swiss_ai_hub.core.persistence.agents.agent_instance_config_summary",
    "AgentInstanceSummary": "swiss_ai_hub.core.persistence.agents.agent_instance_summary",
    "BeanieInitializer": "swiss_ai_hub.core.persistence.beanie_initializer",
    "BrandingImageEntity": "swiss_ai_hub.core.persistence.branding.branding_image_entity",
    "BrandingImageSlot": "swiss_ai_hub.core.persistence.branding.branding_image_slot",
    "TenantBrandingEntity": "swiss_ai_hub.core.persistence.branding.tenant_branding_entity",
    "TenantBrandingValues": "swiss_ai_hub.core.persistence.branding.tenant_branding_values",
    "AgentInSpecsEntity": "swiss_ai_hub.core.persistence.process.process_class_entity",
    "AgentInstanceRef": "swiss_ai_hub.core.persistence.messaging.entities.thread_entity",
    "BearerToken": "swiss_ai_hub.core.persistence.access.entities.bearer_token",
    "BucketEntity": "swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity",
    "ConfigSpecsEntity": "swiss_ai_hub.core.persistence.form.config_specs_entity",
    "CREATED_AT": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DefaultTenantAgentGrant": "swiss_ai_hub.core.persistence.access.default_tenant_agent_grant",
    "DiscoveryRoundEntity": "swiss_ai_hub.core.persistence.discovery.discovery_round_entity",
    "DOCUMENT_ID": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_STORE_NAME": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_TITLE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "EventBucket": "swiss_ai_hub.core.persistence.messaging.entities.types.event_bucket",
    "LLMSpend": "swiss_ai_hub.core.persistence.messaging.entities.types.llm_spend",
    "H1": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "H2": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "H3": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "H4": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "H5": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "H6": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "HASH": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "HumanInSpecsEntity": "swiss_ai_hub.core.persistence.process.process_class_entity",
    "INDEX": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "Ingestor": "swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor",
    "IngestorEntity": "swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor_entity",
    "IngestorType": "swiss_ai_hub.core.persistence.rag.datalake.entities.ingestor_type",
    "SourcePipeline": "swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline",
    "SourcePipelineEntity": "swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline_entity",
    "SourcePipelineType": "swiss_ai_hub.core.persistence.rag.datalake.entities.source_pipeline_type",
    "INSERTED_AT": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "IS_INGESTED": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_CLASSIFICATION_VERSION": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_NORMALIZER_VERSION": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_TYPE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_TYPES": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "DOCUMENT_TYPE_VERSION": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "LANGUAGE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "LocaleStringEntity": "swiss_ai_hub.core.persistence.i18n.locale_string_entity",
    "MilvusIndexType": "swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_factory",
    "MilvusPartitionState": "swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_partition_state",
    "StoredNodeKey": "swiss_ai_hub.core.persistence.rag.vectors.stores.stored_node_key",
    "MilvusVectorStoreConfig": "swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_config",
    "PartitionAwareMilvusVectorStore": (
        "swiss_ai_hub.core.persistence.rag.vectors.stores.partition_aware_milvus_vector_store"
    ),
    "NAMESPACE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NODE_CONTENT_TYPE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NODE_CONTENT_TYPE_FIGURE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NODE_CONTENT_TYPE_TEXT": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NODE_TYPE_CONTENT": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NODE_TYPE_SUMMARY": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NamespaceEntity": "swiss_ai_hub.core.persistence.rag.datalake.entities.namespace_entity",
    "NodeTypeValue": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "NotificationEntity": "swiss_ai_hub.core.persistence.notification.notification_entity",
    "PAGE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "PersistedAgentEventEntity": "swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity",
    "PersistedProcessEventEntity": "swiss_ai_hub.core.persistence.messaging.entities.persisted_process_event_entity",
    "ProcessClassEntity": "swiss_ai_hub.core.persistence.process.process_class_entity",
    "ProcessConfigEntityDocument": "swiss_ai_hub.core.persistence.process.process_config_entity_document",
    "ProgramInSpecsEntity": "swiss_ai_hub.core.persistence.process.process_class_entity",
    "REFERENCE_NAME": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "REFERENCE_URL": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "RefDoc": "swiss_ai_hub.core.persistence.rag.documents.entities.ref_doc",
    "Resolution": "swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity",
    "RoleEntity": "swiss_ai_hub.core.persistence.access.entities.role_entity",
    "SECTION_END_LINE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "SECTION_START_LINE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "SOURCE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "SOURCE_ORIGIN": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "TYPE": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "TenantMetadataEntity": "swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity",
    "ScheduleActor": "swiss_ai_hub.core.persistence.scheduling.schedule_actor",
    "ScheduleBlockReason": "swiss_ai_hub.core.persistence.scheduling.schedule_block_reason",
    "ScheduleEntity": "swiss_ai_hub.core.persistence.scheduling.schedule_entity",
    "ScheduleKind": "swiss_ai_hub.core.persistence.scheduling.schedule_kind",
    "ScheduleRunOutcome": "swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome",
    "ThreadEntity": "swiss_ai_hub.core.persistence.messaging.entities.thread_entity",
    "TimeRange": "swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity",
    "UPDATED_AT": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "UsageLimit": "swiss_ai_hub.core.persistence.access.entities.role_entity",
    "User": "swiss_ai_hub.core.persistence.messaging.entities.thread_entity",
    "OpenWebuiAccountEntity": "swiss_ai_hub.core.persistence.openwebui.openwebui_account_entity",
    "OpenWebuiKnowledgeEntryEntity": "swiss_ai_hub.core.persistence.openwebui.openwebui_knowledge_entry_entity",
    "UserDashboardEntity": "swiss_ai_hub.core.persistence.user.user_dashboard_entity",
    "UserTenantRoleEntity": "swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity",
    "VERSION": "swiss_ai_hub.core.persistence.rag.vectors.node_metadata",
    "VectorStoreFactory": "swiss_ai_hub.core.persistence.rag.vectors",
    "create_milvus_vector_store": "swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_factory",
    "create_mongo_document_store": "swiss_ai_hub.core.persistence.rag.documents.stores.docstore",
    "get_partition_name_for_namespace": "swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_partition_manager",
    "str_to_object_id": "swiss_ai_hub.core.persistence.utils",
}


def __getattr__(name: str):
    if name in _LAZY_IMPORTS:
        from importlib import import_module

        value = getattr(import_module(_LAZY_IMPORTS[name]), name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
