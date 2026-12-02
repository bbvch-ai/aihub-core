from collections.abc import Callable
from typing import Annotated

from mongoengine import DoesNotExist

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.events.agent.user.knowledge_reference import KnowledgeReference
from swiss_ai_hub.core.generative_ai.resources.models.llm.embedding_model_config import EmbeddingModelConfig
from swiss_ai_hub.core.generative_ai.retrievers.knowledge_retriever_config import KnowledgeRetrieverConfig
from swiss_ai_hub.core.generative_ai.retrievers.retrieval_runtime_config import RetrievalRuntimeConfig
from swiss_ai_hub.core.infrastructure.document_ingestion_pipeline.document_ingestion_pipeline_settings import (
    DocumentIngestionPipelineSettings,
)
from swiss_ai_hub.core.persistence.rag.datalake.entities.bucket_entity import BucketEntity
from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_config import MilvusVectorStoreConfig


class ReferencedKnowledge:
    """Retrievers for collections a user referenced at runtime, rather than ones a profile configured.

    Nothing about such a collection is known up front, so each database is searched with the embedding model it was
    indexed with: vectors are only comparable to vectors from the same model.
    """

    @staticmethod
    def partition(
        references: list[KnowledgeReference],
        access_checker: AccessChecker | None,
        namespaces_of: Callable[[str], list[str]],
    ) -> tuple[list[KnowledgeReference], list[KnowledgeReference], list[KnowledgeReference]]:
        """The references to search, those whose collection is gone, and those the user may not read.

        Gone and unreadable are told apart because the user acts on them differently: a gone collection was deleted
        while a chat still referenced it, an unreadable one needs access. A run without a user was started by the
        platform, whose references are its own to make.
        """
        unique = list(dict.fromkeys((reference.database, reference.namespace) for reference in references))
        live = {database: set(namespaces_of(database)) for database in {database for database, _ in unique}}
        searchable, missing, refused = [], [], []
        for database, namespace in unique:
            reference = KnowledgeReference(database=database, namespace=namespace)
            if namespace not in live[database]:
                missing.append(reference)
            elif access_checker is None or access_checker.has_access_to_knowledge_namespace(database, namespace):
                searchable.append(reference)
            else:
                refused.append(reference)
        return searchable, missing, refused

    @staticmethod
    def retrievers(
        references: list[KnowledgeReference], retrieve_k: int, passages_per_document: int | None = None
    ) -> list[RetrievalRuntimeConfig]:
        """One retriever per database, over the referenced collections in it."""
        namespaces_by_database: dict[str, list[str]] = {}
        for reference in references:
            namespaces_by_database.setdefault(reference.database, []).append(reference.namespace)
        return [
            RetrievalRuntimeConfig(
                config=KnowledgeRetrieverConfig(
                    embed_model=EmbeddingModelConfig(model_name=ReferencedKnowledge.embedding_model_of(database)),
                    vector_store=MilvusVectorStoreConfig(collection_name=database, index_namespaces=namespaces),
                    retrieve_k=retrieve_k,
                ),
                passages_per_document=passages_per_document,
            )
            for database, namespaces in namespaces_by_database.items()
        ]

    @staticmethod
    def document_retrievers(
        documents: Annotated[list[tuple[KnowledgeReference, str]], "Each document id with the collection it is in"],
        retrieve_k: int,
    ) -> list[RetrievalRuntimeConfig]:
        """One retriever per collection, over only these documents and with no similarity floor: a question that
        names a file says which document it means, not what is in it, so its sections can match the words poorly."""
        ids_by_collection: dict[tuple[str, str], list[str]] = {}
        for reference, document_id in documents:
            ids_by_collection.setdefault((reference.database, reference.namespace), []).append(document_id)
        return [
            RetrievalRuntimeConfig(
                config=KnowledgeRetrieverConfig(
                    embed_model=EmbeddingModelConfig(model_name=ReferencedKnowledge.embedding_model_of(database)),
                    vector_store=MilvusVectorStoreConfig(collection_name=database, index_namespaces=[namespace]),
                    retrieve_k=retrieve_k,
                    min_similarity=0.0,
                ),
                document_ids=document_ids,
            )
            for (database, namespace), document_ids in ids_by_collection.items()
        ]

    @staticmethod
    def embedding_model_of(database: str) -> str:
        """The model the database is indexed with; one created before the choice existed uses the default."""
        try:
            configuration = BucketEntity.get_bucket_by_db_name(database).configuration or {}
        except DoesNotExist:
            configuration = {}
        return configuration.get("embedding_model") or DocumentIngestionPipelineSettings().EMBEDDING_MODEL
