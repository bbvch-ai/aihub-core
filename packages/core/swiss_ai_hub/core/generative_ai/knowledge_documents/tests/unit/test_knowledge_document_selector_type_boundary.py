from datetime import UTC, datetime

import pytest

from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_criteria import KnowledgeDocumentCriteria
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_listing import KnowledgeDocumentListing
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_reader import KnowledgeDocumentReader
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection import (
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selector import KnowledgeDocumentSelector
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_search_budget import KnowledgeSearchBudget
from swiss_ai_hub.core.generative_ai.knowledge_documents.type_boundary_counts import TypeBoundaryCounts
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair

pytestmark = pytest.mark.unit

_LEGAL = BucketNamespacePair(bucket_name="kb", namespace_name="legal")
_DOCUMENTS = [
    ("hooli/contract-a.pdf", "contract"),
    ("hooli/contract-b.pdf", "contract"),
    ("hooli/sla-c.pdf", "service_level_agreement"),
    ("hooli/scan-d.pdf", None),
    ("initech/contract-e.pdf", "contract"),
    ("initech/policy-f.pdf", "policy"),
    ("initech/scan-g.pdf", None),
]


def _summary(path: str, document_type: str | None) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        collection=_LEGAL,
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type] if document_type else [],
    )


@pytest.fixture(autouse=True)
def _listing(monkeypatch: pytest.MonkeyPatch) -> None:
    async def list_documents(
        collections: list[BucketNamespacePair], budget: KnowledgeSearchBudget
    ) -> KnowledgeDocumentListing:
        return KnowledgeDocumentListing.from_summaries([_summary(*document) for document in _DOCUMENTS])

    monkeypatch.setattr(KnowledgeDocumentReader, "list_documents", list_documents)


def _at(path_glob: str | None = None) -> KnowledgeDocumentSelection:
    return KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria(path_glob=path_glob)])


@pytest.mark.asyncio
async def test_a_strict_type_counts_the_documents_it_leaves_out_by_why() -> None:
    result = await KnowledgeDocumentSelector.resolve(
        [_LEGAL], _at(), limit=10, restricting_types=[DocumentType.CONTRACT], strict_types=True
    )

    assert [document.path for document in result.documents] == [
        "hooli/contract-a.pdf",
        "hooli/contract-b.pdf",
        "initech/contract-e.pdf",
    ]
    assert result.type_boundary == TypeBoundaryCounts(unclassified=2, other_type=2)


@pytest.mark.asyncio
async def test_only_documents_at_the_requests_locations_are_counted() -> None:
    result = await KnowledgeDocumentSelector.resolve(
        [_LEGAL], _at("hooli/**"), limit=10, restricting_types=[DocumentType.CONTRACT], strict_types=True
    )

    assert result.type_boundary == TypeBoundaryCounts(unclassified=1, other_type=1)


@pytest.mark.asyncio
async def test_without_profile_types_nothing_is_counted() -> None:
    result = await KnowledgeDocumentSelector.resolve([_LEGAL], _at(), limit=10)

    assert len(result.documents) == len(_DOCUMENTS)
    assert result.type_boundary is None


@pytest.mark.asyncio
async def test_related_and_unclassified_documents_stay_without_strict() -> None:
    result = await KnowledgeDocumentSelector.resolve(
        [_LEGAL], _at(), limit=10, restricting_types=[DocumentType.CONTRACT]
    )

    assert result.type_boundary is not None
    assert result.type_boundary.unclassified == 0
    assert len(result.documents) == len(_DOCUMENTS) - result.type_boundary.total
