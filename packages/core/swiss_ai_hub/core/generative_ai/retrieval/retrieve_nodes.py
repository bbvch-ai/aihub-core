from typing import Annotated

from llama_index.core.base.embeddings.base import BaseEmbedding
from llama_index.core.schema import NodeWithScore
from llama_index.core.vector_stores import MetadataFilter
from llama_index.core.vector_stores.types import (
    BasePydanticVectorStore,
    FilterCondition,
    FilterOperator,
    MetadataFilters,
    VectorStoreQuery,
    VectorStoreQueryMode,
)

from swiss_ai_hub.core.generative_ai.processors.min_max_score_normalizer import MinMaxScoreNormalizer
from swiss_ai_hub.core.generative_ai.processors.score_scaler_post_processor import ScoreScalerPostProcessor
from swiss_ai_hub.core.generative_ai.resources.models.llm.embedding_query_clamp import EmbeddingQueryClamp
from swiss_ai_hub.core.generative_ai.retrievers.metadata_filter_pair import MetadataFilterPair
from swiss_ai_hub.core.persistence.rag.vectors.node_metadata import DOCUMENT_ID, NAMESPACE, TYPE


def retrieve_nodes(
    message: str,
    embed_model: BaseEmbedding,
    retrieve_k: int,
    index_namespaces: Annotated[list[str] | None, "Namespaces to search; None searches the whole collection"],
    query_mode: VectorStoreQueryMode,
    node_types: list[str],
    vector_store: BasePydanticVectorStore,
    additional_filters: list[MetadataFilterPair] | None = None,
    min_similarity: Annotated[float | None, "Dense results below this cosine similarity are dropped"] = None,
    passages_per_document: Annotated[
        int | None, "At most this many results per document, and retrieve_k counts documents; None does not group"
    ] = None,
    document_ids: Annotated[list[str] | None, "Only these documents; None does not restrict by document"] = None,
) -> list[NodeWithScore] | None:
    """An empty namespace or document list is a scope of nothing and returns no nodes; only ``None`` lifts the filter.

    Documents are matched by equality on the stored id rather than through `MetadataFilterPair`, whose list-contains
    alternative is for metadata that may hold a list, which the id field never does."""
    if retrieve_k <= 0:
        raise ValueError("retrieve_k must be a positive integer")
    if passages_per_document is not None and passages_per_document <= 0:
        raise ValueError("passages_per_document must be a positive integer")
    if passages_per_document is not None and query_mode != VectorStoreQueryMode.DEFAULT:
        raise ValueError("passages_per_document groups the dense search only; use the default query mode")
    if not node_types:
        raise ValueError("node_types must contain at least one entry")
    if (index_namespaces is not None and not index_namespaces) or (document_ids is not None and not document_ids):
        return []

    extra_filters: list[MetadataFilter | MetadataFilters] = [f.to_llama_index() for f in (additional_filters or [])]
    if document_ids:
        extra_filters.append(MetadataFilter(key=DOCUMENT_ID, value=document_ids, operator=FilterOperator.IN))

    if index_namespaces:
        filters = MetadataFilters(
            filters=[
                MetadataFilters(
                    filters=[
                        MetadataFilter(key=NAMESPACE, value=ns),
                        MetadataFilter(key=TYPE, value=nt),
                        *extra_filters,
                    ],
                    condition=FilterCondition.AND,
                )
                for ns in index_namespaces
                for nt in node_types
            ],
            condition=FilterCondition.OR,
        )
    elif extra_filters:
        filters = MetadataFilters(
            filters=[
                MetadataFilters(
                    filters=[MetadataFilter(key=TYPE, value=nt), *extra_filters],
                    condition=FilterCondition.AND,
                )
                for nt in node_types
            ],
            condition=FilterCondition.OR,
        )
    else:
        filters = MetadataFilters(
            filters=[MetadataFilter(key=TYPE, value=nt) for nt in node_types],
            condition=FilterCondition.OR,
        )

    embedding = embed_model.get_text_embedding(EmbeddingQueryClamp.clamp(message, model_name=embed_model.model_name))

    question_query = vector_store.query(
        VectorStoreQuery(
            query_embedding=embedding, similarity_top_k=retrieve_k, filters=filters, mode=query_mode, query_str=message
        ),
        **({"milvus_passages_per_document": passages_per_document} if passages_per_document else {}),
    )

    nodes = [
        NodeWithScore(node=node, score=score) for node, score in zip(question_query.nodes, question_query.similarities)
    ]
    # Only dense scores are cosine similarities: hybrid scores are normalised per query and sparse ones are BM25, so an
    # absolute floor would drop their bottom results however relevant. Neighbours and summaries are added by the
    # caller, after this, for the results kept here.
    if query_mode == VectorStoreQueryMode.DEFAULT and min_similarity:
        nodes = [node for node in nodes if (node.score or 0.0) >= min_similarity]

    if query_mode == VectorStoreQueryMode.SEMANTIC_HYBRID:
        nodes = ScoreScalerPostProcessor(from_min=0, from_max=4).postprocess_nodes(nodes)
    elif query_mode == VectorStoreQueryMode.HYBRID:
        # Milvus hybrid search scores vary based on ranker and data distribution.
        # Use dynamic min-max normalization to produce meaningful relevance percentages.
        nodes = MinMaxScoreNormalizer().postprocess_nodes(nodes)

    return nodes
