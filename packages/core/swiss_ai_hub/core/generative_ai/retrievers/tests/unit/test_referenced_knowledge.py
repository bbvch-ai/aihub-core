"""Collections a user references are searched only while they exist and the user may read them, each database with
the embedding model it was indexed with."""

from unittest.mock import MagicMock, patch

from mongoengine import DoesNotExist

from swiss_ai_hub.core.events.agent.user.knowledge_reference import KnowledgeReference
from swiss_ai_hub.core.generative_ai.retrievers.referenced_knowledge import ReferencedKnowledge

MODULE = "swiss_ai_hub.core.generative_ai.retrievers.referenced_knowledge"


def _reference(database: str, namespace: str) -> KnowledgeReference:
    return KnowledgeReference(database=database, namespace=namespace)


def _access(readable: set[tuple[str, str]]) -> MagicMock:
    access = MagicMock()
    access.has_access_to_knowledge_namespace.side_effect = lambda database, namespace: (database, namespace) in readable
    return access


def _namespaces(database: str) -> list[str]:
    return {"hr": ["policies", "reports"], "legal": ["contracts"]}.get(database, [])


def test_readable_live_collections_are_searched_gone_ones_missing_and_unreadable_ones_refused():
    references = [_reference("hr", "policies"), _reference("hr", "reports"), _reference("hr", "gone")]

    searchable, missing, refused = ReferencedKnowledge.partition(references, _access({("hr", "policies")}), _namespaces)

    assert searchable == [_reference("hr", "policies")]
    assert missing == [_reference("hr", "gone")]
    assert refused == [_reference("hr", "reports")]


def test_a_gone_collection_is_missing_even_for_a_user_who_could_have_read_it():
    references = [_reference("hr", "gone")]

    _, missing, refused = ReferencedKnowledge.partition(references, _access({("hr", "gone")}), _namespaces)

    assert (missing, refused) == ([_reference("hr", "gone")], [])


def test_a_run_without_a_user_searches_every_live_reference():
    references = [_reference("hr", "reports"), _reference("vanished", "x")]

    searchable, missing, refused = ReferencedKnowledge.partition(references, None, _namespaces)

    assert searchable == [_reference("hr", "reports")]
    assert missing == [_reference("vanished", "x")]
    assert refused == []


def test_a_collection_referenced_twice_is_searched_once():
    references = [_reference("hr", "policies"), _reference("hr", "policies")]

    searchable, _, _ = ReferencedKnowledge.partition(references, None, _namespaces)

    assert searchable == [_reference("hr", "policies")]


def test_one_retriever_per_database_with_its_own_embedding_model():
    references = [_reference("hr", "policies"), _reference("legal", "contracts"), _reference("hr", "reports")]
    models = {"hr": "embedding/bge-m3", "legal": "embedding/qwen3"}

    with patch.object(ReferencedKnowledge, "embedding_model_of", side_effect=models.get):
        retrievers = ReferencedKnowledge.retrievers(references, retrieve_k=7)

    shapes = [
        (r.config.vector_store.collection_name, r.config.vector_store.index_namespaces, r.config.embed_model.model_name)
        for r in retrievers
    ]
    assert shapes == [("hr", ["policies", "reports"], "embedding/bge-m3"), ("legal", ["contracts"], "embedding/qwen3")]
    assert {r.config.retrieve_k for r in retrievers} == {7}


def test_the_embedding_model_is_the_one_the_database_was_created_with():
    bucket = MagicMock(configuration={"embedding_model": "embedding/qwen3"})

    with patch(f"{MODULE}.BucketEntity.get_bucket_by_db_name", return_value=bucket):
        assert ReferencedKnowledge.embedding_model_of("legal") == "embedding/qwen3"


def test_a_database_without_a_stored_model_uses_the_deployment_default():
    with (
        patch(f"{MODULE}.BucketEntity.get_bucket_by_db_name", side_effect=DoesNotExist),
        patch(
            f"{MODULE}.DocumentIngestionPipelineSettings", return_value=MagicMock(EMBEDDING_MODEL="embedding/default")
        ),
    ):
        assert ReferencedKnowledge.embedding_model_of("old") == "embedding/default"


def test_retrievers_group_by_document_when_asked():
    with patch.object(ReferencedKnowledge, "embedding_model_of", return_value="embedding/bge-m3"):
        (grouped,) = ReferencedKnowledge.retrievers(
            [_reference("hr", "policies")], retrieve_k=10, passages_per_document=2
        )
        (ungrouped,) = ReferencedKnowledge.retrievers([_reference("hr", "policies")], retrieve_k=10)

    assert (grouped.passages_per_document, ungrouped.passages_per_document) == (2, None)


def test_document_retrievers_search_only_the_named_documents_without_a_similarity_floor():
    documents = [
        (_reference("hr", "policies"), "doc-1"),
        (_reference("legal", "contracts"), "doc-2"),
        (_reference("hr", "policies"), "doc-3"),
    ]

    with patch.object(ReferencedKnowledge, "embedding_model_of", return_value="embedding/bge-m3"):
        retrievers = ReferencedKnowledge.document_retrievers(documents, retrieve_k=10)

    shapes = [
        (r.config.vector_store.collection_name, r.config.vector_store.index_namespaces, r.document_ids)
        for r in retrievers
    ]
    assert shapes == [("hr", ["policies"], ["doc-1", "doc-3"]), ("legal", ["contracts"], ["doc-2"])]
    assert {r.config.min_similarity for r in retrievers} == {0.0}
    assert {r.passages_per_document for r in retrievers} == {None}
