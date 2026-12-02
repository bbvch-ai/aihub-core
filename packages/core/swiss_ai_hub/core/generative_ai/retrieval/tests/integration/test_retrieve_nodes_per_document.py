"""Against a real Milvus: a long document of near-identical chunks cannot take every result when the search is grouped
by document, and a search can be restricted to named documents."""

import uuid
from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest
from llama_index.core.schema import NodeRelationship, RelatedNodeInfo, TextNode
from llama_index.core.vector_stores.types import BasePydanticVectorStore, VectorStoreQueryMode
from pymilvus import MilvusClient

from swiss_ai_hub.core.generative_ai.retrieval.retrieve_nodes import retrieve_nodes
from swiss_ai_hub.core.infrastructure.milvus.milvus_settings import MilvusSettings
from swiss_ai_hub.core.persistence.rag.vectors.node_metadata import (
    DOCUMENT_ID,
    NAMESPACE,
    NODE_TYPE_CONTENT,
    TYPE,
)
from swiss_ai_hub.core.persistence.rag.vectors.stores.milvus_vector_store_factory import create_milvus_vector_store

pytestmark = pytest.mark.integration

_NAMESPACE = "qc_testing"
_QUERY = [1.0, 0.0, 0.0, 0.0]
# The stress-test PDF's repeated pages sit closest to the question; the small files are further away.
_CHUNKS: dict[str, list[list[float]]] = {
    "rich_data_file": [[1.0, 0.01 * index, 0.0, 0.0] for index in range(12)],
    "maths_docx": [[0.8, 0.6, 0.0, 0.0], [0.7, 0.7, 0.1, 0.0]],
    "test_1_docx": [[0.6, 0.0, 0.8, 0.0]],
}


@pytest.fixture(scope="module")
def vector_store() -> Iterator[BasePydanticVectorStore]:
    settings = MilvusSettings()
    client = MilvusClient(uri=settings.URL, token=settings.get_token())
    collection_name = f"per_document_{uuid.uuid4().hex[:8]}"
    store = create_milvus_vector_store(
        client=client,
        collection_name=collection_name,
        embedding_vector_dimension=len(_QUERY),
        uri=settings.URL,
        token=settings.get_token(),
    )
    store.add(
        [
            TextNode(
                id_=f"{document_id}-{index}",
                text=f"Chunk {index} of {document_id}",
                embedding=embedding,
                metadata={NAMESPACE: _NAMESPACE, TYPE: NODE_TYPE_CONTENT, DOCUMENT_ID: document_id},
                relationships={NodeRelationship.SOURCE: RelatedNodeInfo(node_id=document_id)},
            )
            for document_id, embeddings in _CHUNKS.items()
            for index, embedding in enumerate(embeddings)
        ],
        force_flush=True,
    )
    yield store
    client.drop_collection(collection_name)


def _documents_found(vector_store: BasePydanticVectorStore, **options: object) -> list[str]:
    embed_model = MagicMock()
    embed_model.get_text_embedding.return_value = _QUERY
    nodes = retrieve_nodes(
        message="what are the benefits of maths?",
        embed_model=embed_model,
        index_namespaces=[_NAMESPACE],
        query_mode=VectorStoreQueryMode.DEFAULT,
        node_types=[NODE_TYPE_CONTENT],
        vector_store=vector_store,
        **options,
    )
    return [node.node.ref_doc_id for node in nodes]


class TestRetrieveNodesPerDocument:
    def test_ungrouped_the_long_document_takes_every_result(self, vector_store: BasePydanticVectorStore) -> None:
        assert set(_documents_found(vector_store, retrieve_k=10)) == {"rich_data_file"}

    def test_grouped_every_document_gets_its_place(self, vector_store: BasePydanticVectorStore) -> None:
        found = _documents_found(vector_store, retrieve_k=10, passages_per_document=2)

        assert {document: found.count(document) for document in set(found)} == {
            "rich_data_file": 2,
            "maths_docx": 2,
            "test_1_docx": 1,
        }

    def test_a_search_restricted_to_named_documents_finds_only_them(
        self, vector_store: BasePydanticVectorStore
    ) -> None:
        found = _documents_found(vector_store, retrieve_k=10, document_ids=["test_1_docx", "maths_docx"])

        assert sorted(found) == ["maths_docx", "maths_docx", "test_1_docx"]
