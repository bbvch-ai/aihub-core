from datetime import UTC, date, datetime

import pytest
import regex

from swiss_ai_hub.core.generative_ai.document.classification.document_attribute import DocumentAttribute
from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_attribute_condition import (
    DocumentAttributeCondition,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_filter import DocumentMetadataFilter
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_content_pattern import KnowledgeContentPattern
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_content_search import KnowledgeContentSearch
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_criteria import KnowledgeDocumentCriteria
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_listing import KnowledgeDocumentListing
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_reader import KnowledgeDocumentReader
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection import (
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection_result import (
    KnowledgeDocumentSelectionResult,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selector import KnowledgeDocumentSelector
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_search_budget import KnowledgeSearchBudget
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair

pytestmark = pytest.mark.unit

_COLLECTION = BucketNamespacePair(bucket_name="kb", namespace_name="receipts")
_OPERATOR = "Stefan Timme Familiengastronomie e.K."


def _document(path: str, document_type: str | None = "receipt", **values: str | list[str]) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        collection=_COLLECTION,
        path=path,
        filename=path,
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type] if document_type else [],
        document_attributes={f"document_{key}": value for key, value in values.items()},
    )


_BRANCH = _document("branch.pdf", issuer="McDonald's Deutschland LLC", date="2024-05-29")
_FRANCHISE = _document("franchise.pdf", issuer=_OPERATOR, date="2023-05-12")
_GROCER = _document("grocer.pdf", issuer="REWE Markt GmbH", date="2024-01-02")
_LETTER = _document("letter.pdf", "letter", issuer="Initech AG")
_UNCLASSIFIED = _document("scan.pdf", None)
_TEXTS = {
    "branch.pdf": "McDonald's Deutschland LLC\nBig Mac 5.49",
    "franchise.pdf": f"{_OPERATOR}\nBig Mac 5.49\nwww.mcdonalds.de",
    "grocer.pdf": "REWE Markt GmbH\nMilch 1.19",
    "letter.pdf": "Initech AG\nYour visit to McDonald's",
    "scan.pdf": "illegible",
}


def _condition(attribute: DocumentAttribute, contains: str) -> DocumentAttributeCondition:
    return DocumentAttributeCondition(attribute=attribute, contains=contains)


_MCDONALDS = DocumentMetadataFilter(
    types=[DocumentType.RECEIPT], conditions=[_condition(DocumentAttribute.ISSUER, "McDonald's")]
)


@pytest.fixture
def searched(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The patterns searched for, each answered from `_TEXTS` with the pattern the database would be given."""
    patterns: list[str] = []

    async def matching_ids(
        collections: list[BucketNamespacePair], query: str, budget: KnowledgeSearchBudget, *, is_regex: bool
    ) -> set[tuple[str, str, str]]:
        assert is_regex
        patterns.append(query)
        KnowledgeContentPattern(query, is_regex=True)
        return {
            (_COLLECTION.bucket_name, _COLLECTION.namespace_name, path)
            for path, text in _TEXTS.items()
            if regex.search(query, text, regex.IGNORECASE)
        }

    monkeypatch.setattr(KnowledgeContentSearch, "matching_ids", matching_ids)
    return patterns


async def _resolve(
    monkeypatch: pytest.MonkeyPatch,
    documents: list[KnowledgeDocumentSummary],
    metadata_filter: DocumentMetadataFilter,
    period: PathDateRange | None = None,
    named_limit: int | None = None,
) -> KnowledgeDocumentSelectionResult:
    async def list_documents(
        collections: list[BucketNamespacePair], budget: KnowledgeSearchBudget
    ) -> KnowledgeDocumentListing:
        return KnowledgeDocumentListing.from_summaries(documents)

    monkeypatch.setattr(KnowledgeDocumentReader, "list_documents", list_documents)
    selection = KnowledgeDocumentSelection(
        any_of=[KnowledgeDocumentCriteria()], path_date_range=period, metadata_filter=metadata_filter
    )
    return await KnowledgeDocumentSelector.resolve([_COLLECTION], selection, limit=100, named_limit=named_limit)


def _paths(result: KnowledgeDocumentSelectionResult) -> list[str]:
    return [document.path for document in result.documents]


@pytest.mark.parametrize(
    ("name", "text", "found"),
    [
        ("McDonald's", "MCDONALD'S Restaurant", True),
        ("McDonald's", "McDonald’s", True),
        ("McDonald's", "www.mcdonalds.de/gutschein", True),
        ("McDonalds", "McDonald's", True),
        ("Greitens for Missouri", "CUSTOMER: GREITENS FOR\nMISSOURI", True),
        ("dm", "dm-drogerie markt", True),
        ("dm", "admin", False),
        ("Meyer", "Meyerhoff GmbH", False),
        ("Müller", "MÜLLER Handels AG", True),
        ("Hooli|Initech", "Initech AG", True),
        ("C&A", "C & A Mode", True),
    ],
)
def test_a_name_is_found_as_whole_words_whatever_its_punctuation(name: str, text: str, found: bool) -> None:
    patterns = _condition(DocumentAttribute.ISSUER, name).name_patterns()

    assert any(regex.search(pattern, text, regex.IGNORECASE) for pattern in patterns) is found


def test_only_names_of_parties_are_searched_for() -> None:
    assert _condition(DocumentAttribute.REFERENCE_NUMBER, "INV-1701619").name_patterns() == []
    assert _condition(DocumentAttribute.CURRENCY, "CHF").name_patterns() == []
    assert _condition(DocumentAttribute.ISSUER, "&").name_patterns() == []


def test_many_alternatives_are_split_into_patterns_a_search_accepts() -> None:
    names = [f"Supplier Number {number} Aktiengesellschaft" for number in range(40)]

    patterns = _condition(DocumentAttribute.PARTIES, "|".join(names)).name_patterns()

    assert len(patterns) > 1
    for pattern in patterns:
        KnowledgeContentPattern(pattern, is_regex=True)
    assert all(any(regex.search(pattern, name) for pattern in patterns) for name in names)


@pytest.mark.asyncio
@pytest.mark.parametrize("attribute", [DocumentAttribute.ISSUER, DocumentAttribute.PARTIES])
async def test_a_document_recorded_under_its_operator_is_kept_when_its_text_names_the_brand(
    monkeypatch: pytest.MonkeyPatch, searched: list[str], attribute: DocumentAttribute
) -> None:
    documents = [
        document.model_copy(
            update={
                "document_attributes": {
                    **document.document_attributes,
                    "document_parties": [document.document_attributes["document_issuer"]],
                }
            }
        )
        for document in (_BRANCH, _FRANCHISE, _GROCER)
    ]
    brand = DocumentMetadataFilter(types=[DocumentType.RECEIPT], conditions=[_condition(attribute, "McDonald's")])

    result = await _resolve(monkeypatch, documents, brand)

    assert _paths(result) == ["branch.pdf", "franchise.pdf"]
    assert result.metadata is not None
    assert (result.metadata.matched, result.metadata.unknown, result.metadata.excluded) == (1, 1, 1)
    assert (result.metadata.named_in_text, result.metadata.excluded_by_name) == (1, 1)
    assert result.metadata.excluded_examples == ["grocer.pdf"]


@pytest.mark.asyncio
async def test_an_unrecorded_document_no_longer_hides_the_named_one(
    monkeypatch: pytest.MonkeyPatch, searched: list[str]
) -> None:
    """Without a match, one document without values was enough to keep the filter from being set aside."""
    result = await _resolve(monkeypatch, [_FRANCHISE, _GROCER, _UNCLASSIFIED], _MCDONALDS)

    assert _paths(result) == ["franchise.pdf", "scan.pdf"]


@pytest.mark.asyncio
async def test_a_name_in_the_text_does_not_outweigh_another_type_or_date(
    monkeypatch: pytest.MonkeyPatch, searched: list[str]
) -> None:
    year_2024 = PathDateRange(start=date(2024, 1, 1), end=date(2024, 12, 31))

    result = await _resolve(monkeypatch, [_BRANCH, _FRANCHISE, _LETTER], _MCDONALDS, year_2024)

    assert _paths(result) == ["branch.pdf"]
    assert searched == []
    assert result.metadata is not None
    assert result.metadata.excluded_by_name == 0


@pytest.mark.asyncio
async def test_an_invoice_number_still_excludes(monkeypatch: pytest.MonkeyPatch, searched: list[str]) -> None:
    other = _document("franchise.pdf", "invoice", reference_number="4711", issuer=_OPERATOR)
    wanted = _document("branch.pdf", "invoice", reference_number="4712", issuer="McDonald's")
    invoice = DocumentMetadataFilter(
        conditions=[
            _condition(DocumentAttribute.REFERENCE_NUMBER, "4712"),
            _condition(DocumentAttribute.ISSUER, "McDonald's"),
        ]
    )

    assert _paths(await _resolve(monkeypatch, [other, wanted], invoice)) == ["branch.pdf"]


@pytest.mark.asyncio
async def test_every_missing_name_must_stand_in_the_text(monkeypatch: pytest.MonkeyPatch, searched: list[str]) -> None:
    both = DocumentMetadataFilter(
        conditions=[
            _condition(DocumentAttribute.PARTIES, "McDonald's"),
            _condition(DocumentAttribute.PARTIES, "Hooli"),
        ]
    )
    kept = _document("kept.pdf", parties=["McDonald's", "Hooli"])
    franchise = _document("franchise.pdf", parties=[_OPERATOR])

    assert _paths(await _resolve(monkeypatch, [kept, franchise], both)) == ["kept.pdf"]


@pytest.mark.asyncio
async def test_without_an_exclusion_by_name_no_text_is_searched(
    monkeypatch: pytest.MonkeyPatch, searched: list[str]
) -> None:
    await _resolve(monkeypatch, [_BRANCH, _LETTER, _UNCLASSIFIED], _MCDONALDS)

    assert searched == []


@pytest.mark.asyncio
async def test_a_name_too_common_to_read_leaves_the_filter_as_it_is(
    monkeypatch: pytest.MonkeyPatch, searched: list[str]
) -> None:
    result = await _resolve(monkeypatch, [_BRANCH, _FRANCHISE], _MCDONALDS, named_limit=1)

    assert _paths(result) == ["branch.pdf"]
    assert result.metadata is not None
    assert (result.metadata.named_beyond_limit, result.metadata.named_in_text) == (1, 0)


@pytest.mark.asyncio
async def test_a_search_out_of_time_leaves_the_filter_as_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    async def matching_ids(
        collections: list[BucketNamespacePair], query: str, budget: KnowledgeSearchBudget, *, is_regex: bool
    ) -> set[tuple[str, str, str]]:
        raise budget.exhausted()

    monkeypatch.setattr(KnowledgeContentSearch, "matching_ids", matching_ids)

    result = await _resolve(monkeypatch, [_BRANCH, _FRANCHISE], _MCDONALDS)

    assert _paths(result) == ["branch.pdf"]
    assert result.metadata is not None
    assert result.metadata.names_unsearched
