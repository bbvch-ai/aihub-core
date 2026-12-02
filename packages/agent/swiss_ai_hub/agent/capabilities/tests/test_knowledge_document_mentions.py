"""A question that names a file by its name, as in "read file test 1", names the document it means: those documents are
found by name, as whole words and regardless of case, accents and separators."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.generative_ai import BucketNamespacePair, KnowledgeDocumentListing, KnowledgeDocumentSummary

from swiss_ai_hub.agent.capabilities.knowledge.knowledge_document_mentions import KnowledgeDocumentMentions

MODULE = "swiss_ai_hub.agent.capabilities.knowledge.knowledge_document_mentions"
QC_TESTING = KnowledgeReference(database="qcdb", namespace="qc_testing")
LEGAL = KnowledgeReference(database="legaldb", namespace="contracts")


def _summary(document_id: str, path: str, bucket: str = "qc-bucket", namespace: str = "qc_testing"):
    return KnowledgeDocumentSummary(
        id=document_id,
        collection=BucketNamespacePair(bucket_name=bucket, namespace_name=namespace),
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type=path.rsplit(".", 1)[-1],
        updated_at=datetime(2026, 11, 19, tzinfo=UTC),
    )


QC_FILES = [
    _summary("test-1", "test 1.docx"),
    _summary("test-10", "test 10.docx"),
    _summary("matrix", "OpenWebUI_Feature_Role_Matrix.xlsx"),
    _summary("maths", "maths/Using Maths in Your Everyday Life.docx"),
    _summary("ab", "ab.pdf"),
]


async def _mentioned(question: str, documents: list[KnowledgeDocumentSummary] = QC_FILES) -> list:
    buckets = {"qcdb": "qc-bucket", "legaldb": "legal-bucket"}
    with (
        patch(
            f"{MODULE}.KnowledgeCollectionResolver.pair_of",
            side_effect=lambda reference: BucketNamespacePair(
                bucket_name=buckets[reference.database], namespace_name=reference.namespace
            ),
        ),
        patch(
            f"{MODULE}.KnowledgeDocumentReader.list_documents",
            new=AsyncMock(return_value=KnowledgeDocumentListing.from_summaries(documents)),
        ),
    ):
        return await KnowledgeDocumentMentions.in_question([QC_TESTING, LEGAL], question)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("đọc file test 1", ["test-1"]),
        ("Read TEST 1.docx please", ["test-1"]),
        ("summarize test 10", ["test-10"]),
        ("what does the openwebui feature role matrix say about admins?", ["matrix"]),
        ("Using maths in your everyday life: what are the benefits?", ["maths"]),
        ("what are the benefits of maths?", []),
        ("tell me about ab testing", []),
    ],
)
async def test_documents_are_found_by_the_name_the_question_uses(question: str, expected: list[str]):
    assert [document_id for _, document_id in await _mentioned(question)] == expected


@pytest.mark.asyncio
async def test_a_named_document_comes_with_the_reference_of_its_collection():
    contract = _summary("nda", "NDA template.docx", bucket="legal-bucket", namespace="contracts")

    assert await _mentioned("check the nda template", [*QC_FILES, contract]) == [(LEGAL, "nda")]
