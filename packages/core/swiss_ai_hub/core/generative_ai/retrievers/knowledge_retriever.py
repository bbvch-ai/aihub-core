from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.generative_ai.document.types.ingested_node import IngestedNode
from swiss_ai_hub.core.generative_ai.retrieval.retrieve_nodes import retrieve_nodes
from swiss_ai_hub.core.generative_ai.retrieval.retrieve_parent_summary_nodes import retrieve_parent_summary_nodes
from swiss_ai_hub.core.generative_ai.retrieval.retrieve_prev_next_nodes import retrieve_prev_next_nodes
from swiss_ai_hub.core.generative_ai.retrievers.base_retriever import BaseRetriever
from swiss_ai_hub.core.generative_ai.retrievers.knowledge_retriever_config import KnowledgeRetrieverConfig
from swiss_ai_hub.core.generative_ai.retrievers.metadata_filter_pair import MetadataFilterPair
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.infrastructure.litellm.lite_llm_credentials import LiteLLMCredentials
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn


class KnowledgeRetriever(BaseRetriever):
    """Retriever for knowledge from a vector store (Milvus)."""

    def __init__(
        self,
        config: KnowledgeRetrieverConfig,
        additional_metadata_filters: list[MetadataFilterPair] | None = None,
        passages_per_document: int | None = None,
        document_ids: list[str] | None = None,
    ):
        super().__init__(config)
        self.config: KnowledgeRetrieverConfig = config
        self.additional_metadata_filters: list[MetadataFilterPair] = additional_metadata_filters or []
        self.passages_per_document: int | None = passages_per_document
        self.document_ids: list[str] | None = document_ids

    @trace_fn
    async def retrieve(self, query: str, t: LocaleHandler, user: UserIdentity | None = None) -> list[IngestedNode]:
        """Retrieve nodes from the vector store matching the query."""
        credentials = await LiteLLMCredentials.for_user(user)
        embed_model, _ = self.config.embed_model.to_llama_index(
            extra_headers=credentials.headers, api_key=credentials.api_key
        )
        vector_store = self.config.vector_store.to_llama_index()

        nodes = retrieve_nodes(
            message=query,
            embed_model=embed_model,
            retrieve_k=self.config.retrieve_k,
            index_namespaces=self.config.vector_store.namespace_filter,
            query_mode=self.config.query_mode,
            node_types=self.config.node_types,
            vector_store=vector_store,
            additional_filters=self.additional_metadata_filters,
            min_similarity=self.config.min_similarity,
            passages_per_document=self.passages_per_document,
            document_ids=self.document_ids,
        )

        if not nodes:
            return []

        if self.config.retrieve_prev_next:
            nodes = retrieve_prev_next_nodes(
                nodes=nodes,
                vector_store=vector_store,
                num_nodes=self.config.retrieve_prev_next.num_nodes,
                prev_next_mode=self.config.retrieve_prev_next.mode,
            )

        if self.config.retrieve_summaries:
            nodes = retrieve_parent_summary_nodes(
                nodes=nodes,
                vector_store=vector_store,
                max_levels=self.config.retrieve_summaries.max_parent_levels,
            )

        return [IngestedNode.from_llama_index_node_with_score(node) for node in nodes]
