"""A collection the profile does not read is refused when the request clearly names one, and only then."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import KnowledgeReference, ToolCallApprovedEvent, ToolResultEvent
from swiss_ai_hub.core.generative_ai import BucketNamespacePair, KnowledgeDocumentListing, LLMConfig

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_reading import ExtractionCallReading
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answers import ExtractionRequestAnswers
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.record_extraction.written_collection import WrittenCollection
from swiss_ai_hub.agent.capabilities.tests.test_knowledge_document_tools import _summary
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
READING = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request.ExtractionRequestReading.ask"


def _collection(identifier: str, label: str) -> KnowledgeDocumentCollection:
    database, namespace = identifier.split("/")
    pair = BucketNamespacePair(bucket_name=database, namespace_name=namespace)
    return KnowledgeDocumentCollection(identifier=identifier, collection=pair, label=label)


SCOPE = KnowledgeDocumentRunScope(
    collections=[
        _collection("adrian/invoices", "Adrian Rechnungen"),
        _collection("adrian/receipts", "Adrian Quittungen"),
    ]
)
LISTING = KnowledgeDocumentListing.from_summaries([_summary("tim/2025/invoice-118382.pdf"), _summary("net/a.pdf")])
INVOICES = RequestedLocation(collection="adrian/invoices", path_glob=None, path_regex=None)


def _reading(*outside: str, locations: list[RequestedLocation] | None = None) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=locations or [],
        fields="party, date",
        instructions=None,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
        outside_collections=list(outside),
    )


def _checked(reading: ExtractionRequestAnswer, message: str) -> ExtractionRequestAnswer:
    return CollectionBoundary.checked(reading, message, message, False, [], SCOPE, LISTING)


async def _read(reading: ExtractionRequestAnswer, message: str, **options: object) -> ExtractionRequestAnswer:
    history = [ChatMessage(role=MessageRole.USER, content=message)]
    with patch(READING, AsyncMock(return_value=reading)):
        read = await WholeScopeRequest.read(
            history, SCOPE, LISTING, LLMConfig(model_name="m"), None, False, MagicMock(), None, T, **options
        )
    assert read is not None
    return read


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("contracts", "all contracts from the collection contracts"),
        ("contracts", 'Verträge in der Sammlung "contracts" auflisten'),
        ("contracts", "parties from the contracts collection"),
        ("contracts", "Parteien aus der contracts-Sammlung"),
        ("contracts", "die Sammlung namens **contracts**"),
        ("contracts", "aus den Sammlungen invoices und contracts"),
        ("contracts", "from the collections invoices, receipts and contracts"),
        ("adrian-slas", "Reaktionszeiten aus der Sammlung adrian-slas"),
        ("contrats", "les dates de la collection « contrats »"),
        ("contratti", "le date della raccolta contratti"),
        ("Alte Verträge", "aus der Sammlung Alte  Verträge"),
        ("tangdrive/invoices", "number and total from tangdrive/invoices"),
    ],
)
def test_wording_that_clearly_names_a_collection(name: str, message: str):
    assert WrittenCollection.is_clear(name, message, ["invoices", "receipts"])


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("contracts", "all contracts with ti&m"),
        ("contracts", "the amounts from contracts"),
        ("contracts", "our collection of contracts with Hooli"),
        ("Verträge", "unsere Sammlung der Verträge mit Hooli"),
        ("contrats", "notre collection de contrats"),
        ("contratti", "la nostra raccolta di contratti"),
        ("contracts", "the invoices in this collection and contracts with Hooli"),
        ("contracts", "read the whole collection. Contracts only, please"),
        ("contracts", "amounts from contracts\ncollection: invoices"),
        ("contracts/invoices", "totals of all contracts/invoices"),
        ("Verträge/Rechnungen", "Beträge aller Verträge/Rechnungen"),
    ],
)
def test_wording_that_may_mean_a_type_or_a_topic(name: str, message: str):
    assert not WrittenCollection.is_clear(name, message, ["invoices", "receipts"])


def test_a_collection_put_in_place_of_the_unknown_one_is_refused():
    reading = _checked(_reading("adrian-slas", locations=[INVOICES]), "times from the collection adrian-slas")

    refusal = CollectionBoundary.refusal(reading, SCOPE, T)

    assert refusal is not None
    assert "`adrian-slas`" in refusal
    assert "Adrian Rechnungen, Adrian Quittungen" in refusal
    assert "nothing was read" in refusal


def test_a_known_collection_named_next_to_an_unknown_one_is_read_and_the_other_reported():
    reading = _checked(
        _reading("contracts", locations=[INVOICES]), "dates from the collections adrian/invoices and contracts"
    )

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert reading.locations == [INVOICES]
    lines = CollectionBoundary.lines(reading, SCOPE, T)
    assert len(lines) == 1
    assert lines[0].startswith("**Not read:** `contracts`")
    assert "`adrian/invoices`" in lines[0]


def test_an_unclear_name_goes_ahead_with_a_line_first_in_the_answer():
    reading = _checked(_reading("contracts"), "the amounts from contracts")

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    first = UnderstoodRequest.text(reading, SCOPE, False, T).split("\n")[1]
    assert first.startswith("- **Please check:** `contracts`")
    assert "Adrian Rechnungen, Adrian Quittungen" in first


@pytest.mark.parametrize(
    "name", ["invoices", "adrian/invoices", "adrian", "adrian-rechnungen", "Adrian Quittungen", "tim", "tim/2025"]
)
def test_a_name_in_scope_is_never_outside(name: str):
    reading = _checked(_reading(name), f"totals from the collection {name}")

    assert reading.outside_collections == []
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert CollectionBoundary.lines(reading, SCOPE, T) == []


def test_a_name_the_message_does_not_hold_is_dropped():
    assert _checked(_reading("archive"), "all contracts").outside_collections == []


def test_a_database_and_collection_the_model_joined_keep_the_part_the_message_holds():
    reading = _checked(_reading("adrian/slas"), "in database adrian, collection slas")

    assert reading.refused_collections == ["slas"]


@pytest.mark.asyncio
async def test_a_file_the_message_names_is_read_whatever_collection_it_names():
    message = "total of invoice-118382.pdf from the collection contracts"

    reading = await _read(_reading("contracts", locations=[INVOICES]), message)

    assert [location.path_glob for location in reading.locations] == ["**/invoice-118382.pdf"]
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None


@pytest.mark.asyncio
async def test_a_location_typed_into_the_form_replaces_the_collection_named_before():
    message = "dates from the collections invoices and contracts"

    reading = await _read(_reading("contracts", locations=[INVOICES]), message, written_location="invoices")

    assert reading.outside_collections == []
    assert reading.locations == [INVOICES]


@pytest.mark.asyncio
async def test_an_unknown_collection_typed_into_the_form_is_refused_without_the_word():
    reading = await _read(_reading("contracts"), "party and date", written_location="contracts")

    assert reading.refused_collections == ["contracts"]


def test_a_collection_named_only_in_an_earlier_message_is_reported_but_not_refused():
    conversation = "dates from the collection contracts\nthen from all documents"

    reading = CollectionBoundary.checked(
        _reading("contracts"), "then from all documents", conversation, False, [], SCOPE, LISTING
    )

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert len(CollectionBoundary.lines(reading, SCOPE, T)) == 1


def test_dropping_the_location_in_the_form_drops_the_outside_collection():
    understood = _checked(
        _reading("contracts", locations=[INVOICES]), "dates from the collections invoices and contracts"
    )

    applied = ExtractionRequestAnswers(
        reading=understood, correction=None, dropped=ExtractionRequestAnswers._cleared({"where"})
    ).applied(understood)

    assert (applied.locations, applied.outside_collections, applied.refused_collections) == ([], [], [])


@pytest.mark.parametrize(("ignored", "refused"), [(["slas"], True), (["slas", "invoices"], False), ([], False)])
def test_references_that_pick_nothing_in_the_profile_are_refused(ignored: list[str], refused: bool):
    references = [KnowledgeReference(database="adrian", namespace=namespace) for namespace in ignored]
    outside = [reference for reference in references if reference.namespace == "slas"]

    refusal = CollectionBoundary.reference_refusal(references, SCOPE.model_copy(update={"ignored": outside}), T)

    assert (refusal is not None) is refused
    assert not refused or "`adrian/slas`" in refusal


def test_the_reading_model_cannot_refuse_by_itself():
    assert "refused_collections" not in ExtractionRequestAnswer.model_json_schema()["properties"]


def test_a_models_extraction_call_gets_the_refusal_as_its_result():
    call = MagicMock(spec=ToolCallApprovedEvent, tool_call_id="1")
    call.name = "extract_records"
    reading = _checked(_reading("contracts"), "from the collection contracts")

    result = ExtractionCallReading.extraction(call, reading, SCOPE, LISTING, T)

    assert isinstance(result, ToolResultEvent)
    assert "`contracts`" in result.content


@pytest.mark.parametrize("locale", ["de", "en", "fr", "it"])
def test_every_text_exists_in_every_language(locale: str):
    t = AgentLocaleHandler(locale)
    for reading in (
        _checked(_reading("contracts"), "from the collection contracts"),
        _checked(_reading("contracts"), "from contracts"),
    ):
        texts = [CollectionBoundary.refusal(reading, SCOPE, t) or "", *CollectionBoundary.lines(reading, SCOPE, t)]
        assert all("agent.record_extraction" not in text and "%{" not in text for text in texts)
        assert "`contracts`" in "".join(texts)
