"""The listing tool narrows by the type and the values ingestion recorded, never past the profile's boundary, and says
what it could not tell, since no judge reads a listing afterwards."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentMetadataFilter,
    DocumentType,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
    PathDateRange,
)
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_fields import KnowledgeDocumentFields
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools import (
    LISTING_PAGE_SIZE,
    KnowledgeDocumentTools,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.narrowed_listing import NarrowedListing
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

TOOLS = "swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools"
FINANCE = BucketNamespacePair(bucket_name="finance-db", namespace_name="files")
YEAR_2025 = {"period_start": "2025-01-01", "period_end": "2025-12-31"}
HOOLI = [{"attribute": "document_parties", "contains": "hooli"}]


class DocumentToolsConfig(KnowledgeDocumentFields, AgentConfig):
    pass


def _document(path: str, document_type: str | None = None, **values: object) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path.replace("/", "-"),
        collection=FINANCE,
        collection_name="finance/files",
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        document_type=document_type,
        document_types=[document_type] if document_type else [],
        document_attributes=values,
    )


CORPUS = [
    _document("scan_0042.pdf", "contract", document_parties=["Hooli AG"], document_date="2024-02-01"),
    _document("acme.pdf", "contract", document_parties=["Acme"], document_date="2025-02-01"),
    _document("offer_a.pdf", "offer", document_date="2025-05-01"),
    _document("offer_b.pdf", "offer", document_date="2024-05-01"),
    _document("invoice.pdf", "invoice", document_date="2025-06-01"),
    _document("unread.pdf"),
]


def _tools() -> KnowledgeDocumentTools:
    config = DocumentToolsConfig(
        agent_id="documents",
        name=LocaleString(en="Documents"),
        description=LocaleString(en="Documents fixture"),
        knowledge_documents=KnowledgeDocumentConfig(enabled=True),
    )
    return KnowledgeDocumentTools(
        ToolContext(agent_config=config, displayer=MagicMock(spec=EventDisplayer), t=AgentLocaleHandler("en"))
    )


async def _list(
    documents: list[KnowledgeDocumentSummary], types: list[DocumentType] | None = None, **arguments: object
) -> str:
    scope = KnowledgeDocumentRunScope(
        collections=[KnowledgeDocumentCollection(identifier="finance/files", collection=FINANCE, label="Files")],
        restricting_types=types or [],
    )
    listing = KnowledgeDocumentListing.from_summaries(documents)
    with (
        patch(f"{TOOLS}.KnowledgeDocumentScope.for_tool", AsyncMock(return_value=scope)),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        return await _tools().list_knowledge_documents(**{"path_glob": "**", **arguments})


def _rows(text: str) -> dict[str, list[str]]:
    lines = text.splitlines()
    first = next(index for index, line in enumerate(lines) if line.startswith("id | ")) + 1
    return {cells[2]: cells[4:] for cells in (line.split(" | ") for line in lines[first:])}


@pytest.mark.asyncio
async def test_a_type_and_a_party_list_the_contract_whose_name_does_not_tell_and_mark_the_unread_one():
    text = await _list(CORPUS, document_types=["contract"], attribute_conditions=HOOLI)

    assert _rows(text) == {"scan_0042.pdf": ["contract", "yes"], "unread.pdf": ["-", "unknown"]}
    assert "The type and attribute filter matched 1 and left out 4; 1 marked unknown and listed last" in text


@pytest.mark.asyncio
async def test_a_period_counts_against_the_recorded_date_and_a_related_type_is_only_unknown():
    text = await _list(CORPUS, document_types=["offer"], **YEAR_2025)

    assert _rows(text) == {
        "invoice.pdf": ["invoice", "unknown"],
        "offer_a.pdf": ["offer", "yes"],
        "unread.pdf": ["-", "unknown"],
    }
    assert "of the documents listed, 3 have no date in their path" in text


@pytest.mark.asyncio
async def test_a_filter_no_document_meets_lists_nothing_instead_of_everything():
    text = await _list(CORPUS[2:5], document_types=["contract"])

    assert text.startswith("No document matches the type and attribute filter")
    assert "rule out all 3 documents" in text
    assert "Left out, for example: 'invoice.pdf', 'offer_a.pdf', 'offer_b.pdf'" in text
    assert "Recorded types in scope" in text
    assert "id | " not in text


@pytest.mark.asyncio
async def test_without_a_filter_the_types_in_scope_are_named_and_no_document_is_left_out():
    text = await _list(CORPUS)

    assert len(_rows(text)) == len(CORPUS)
    assert "contract (2: document_date, " in text
    assert "no type recorded (1)" in text
    assert "| pages | type\n" in text
    assert "match" not in text


@pytest.mark.asyncio
async def test_other_is_not_named_as_a_type_to_filter_by():
    text = await _list([*CORPUS, _document("misc.pdf", "other")])

    assert "other or no type recorded (2)" in text
    assert "other (" not in text
    assert _rows(text)["misc.pdf"] == ["other"]


@pytest.mark.asyncio
async def test_a_period_that_leaves_out_every_path_is_named_as_the_reason_rather_than_the_filter():
    text = await _list([_document("2023/a.pdf", "contract")], document_types=["offer"], **YEAR_2025)

    assert text.startswith("No document path matches within the period")


@pytest.mark.parametrize(("wanted", "in_range", "undated"), [("contract", 1, 1), ("report", 0, 0)])
def test_the_period_counts_describe_the_documents_the_filter_keeps(wanted: str, in_range: int, undated: int):
    documents = [
        _document("2025/a.pdf", "contract"),
        _document("b.pdf", "contract"),
        _document("2025/c.pdf", "offer"),
        _document("2023/d.pdf", "contract"),
    ]

    narrowed = NarrowedListing.of(
        KnowledgeDocumentListing.from_summaries(documents),
        PathDateRange.written("2025-01-01", "2025-12-31"),
        DocumentMetadataFilter.of([DocumentType(wanted)], []),
    )

    assert len(narrowed.documents) == in_range + undated
    assert (narrowed.path_dates.in_range, narrowed.path_dates.undated) == (in_range, undated)
    assert narrowed.path_dates.excluded == 1


@pytest.mark.parametrize("empty", [None, []])
@pytest.mark.asyncio
async def test_a_collection_that_was_never_classified_lists_as_before(empty: list | None):
    text = await _list([_document("a.pdf"), _document("b.pdf")], document_types=empty, attribute_conditions=empty)

    assert text.splitlines()[1:] == [
        "id | collection | path | pages",
        "a.pdf | finance/files | a.pdf | -",
        "b.pdf | finance/files | b.pdf | -",
    ]


@pytest.mark.asyncio
async def test_a_filter_on_a_collection_that_was_never_classified_keeps_every_document_as_unknown():
    text = await _list([_document("a.pdf"), _document("b.pdf")], document_types=["contract"])

    assert _rows(text) == {"a.pdf": ["unknown"], "b.pdf": ["unknown"]}
    assert "No document in scope has a recorded type to filter by" in text
    assert "search_knowledge_content or rank_knowledge_documents" in text
    assert "read them to tell" not in text


@pytest.mark.asyncio
async def test_a_match_stands_before_pages_of_documents_nobody_can_tell_anything_about():
    unread = [_document(f"a/{index:03d}.pdf") for index in range(LISTING_PAGE_SIZE * 2)]
    documents = [*unread, _document("y.pdf", "contract"), _document("z.pdf", "contract")]

    first = list(_rows(await _list(documents, document_types=["contract"])))
    second = list(_rows(await _list(documents, document_types=["contract"], offset=LISTING_PAGE_SIZE)))

    assert first[:3] == ["y.pdf", "z.pdf", "a/000.pdf"]
    assert second[0] == f"a/{LISTING_PAGE_SIZE - 2:03d}.pdf"


@pytest.mark.asyncio
async def test_a_secondary_type_is_shown_and_named_as_a_type_in_scope():
    mixed = _document("mix.pdf", "offer").model_copy(update={"document_types": ["offer", "contract"]})

    text = await _list([mixed, _document("i.pdf", "invoice")], document_types=["contract"])

    assert _rows(text) == {"mix.pdf": ["offer, contract", "yes"]}
    assert "contract (1: " in text
    assert "no type recorded" not in text


@pytest.mark.asyncio
async def test_an_empty_listing_names_what_the_period_left_out_before_the_filter():
    documents = [_document("2023/c.pdf", "contract"), _document("r.pdf", "report")]

    text = await _list(documents, document_types=["contract"], **YEAR_2025)

    assert "rule out all 1 documents at this path and period" in text
    assert "The period had already left out 1 documents" in text


@pytest.mark.asyncio
async def test_a_filter_never_leaves_the_types_of_the_profile():
    text = await _list(CORPUS, types=[DocumentType.CONTRACT], document_types=["invoice"])

    assert "invoice.pdf" not in text
    assert "offer (" not in text


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"document_types": ["memo"]}, "must be a list of these types: invoice, .*email_thread\\."),
        ({"attribute_conditions": [{"attribute": "document_date", "at_least": "soon"}]}, "conditions on document_date"),
        ({"attribute_conditions": [{"attribute": "document_parties"}]}, "conditions on document_parties"),
        (
            {"attribute_conditions": [{"attribute_name": "document_parties", "value": "Hooli"}]},
            'must look like .*"attribute": "document_parties", "contains": "Hooli"',
        ),
    ],
)
@pytest.mark.asyncio
async def test_a_filter_code_cannot_compare_fails_the_call(arguments: dict, message: str):
    with pytest.raises(ValueError, match=message):
        await _list(CORPUS, **arguments)


@pytest.mark.asyncio
async def test_a_filtered_listing_pages_over_what_the_filter_keeps():
    contracts = [_document(f"c{index:03d}.pdf", "contract") for index in range(LISTING_PAGE_SIZE + 5)]
    documents = [*contracts, *(_document(f"i{index}.pdf", "report") for index in range(9))]

    first = await _list(documents, document_types=["contract"])
    second = await _list(documents, document_types=["contract"], offset=LISTING_PAGE_SIZE)

    assert first.startswith(f"Documents 1-60 of 65; more with offset={LISTING_PAGE_SIZE}.")
    assert second.startswith("Documents 61-65 of 65.")
    assert "Recorded types in scope" not in second


@pytest.mark.asyncio
async def test_a_first_page_with_every_type_in_scope_fits_the_loops_result_room():
    kinds = [kind.value for kind in DocumentType]
    documents = [
        _document(f"invoices/2025/inv-{index:03d}.pdf", kinds[index % len(kinds)]) for index in range(LISTING_PAGE_SIZE)
    ]

    text = await _list(documents)

    assert len(text) / 4 < 4000


def test_the_model_is_offered_the_catalogs_types_and_attributes():
    tool = next(tool for tool in _tools().to_tool_list() if tool.metadata.name == "list_knowledge_documents")
    schema = str(tool.metadata.get_parameters_dict())

    assert {"document_types", "attribute_conditions"} <= set(tool.metadata.get_parameters_dict()["properties"])
    assert all(kind.value in schema for kind in DocumentType)
    assert '{"attribute": "document_parties", "contains": "Hooli"}' in schema
