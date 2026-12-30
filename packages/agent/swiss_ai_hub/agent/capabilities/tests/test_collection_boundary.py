"""A collection the profile does not read is refused when the request clearly names one, and only then."""

from time import perf_counter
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
        _collection("adrian/invoices", "Adrian Archiv / Rechnungen"),
        _collection("adrian/receipts", "Adrian Archiv / Quittungen"),
    ]
)
LISTING = KnowledgeDocumentListing.from_summaries([_summary("tim/2025/invoice-118382.pdf"), _summary("net/a.pdf")])
INVOICES = RequestedLocation(collection="adrian/invoices", path_glob=None, path_regex=None)
TIM = RequestedLocation(collection=None, path_glob="tim/**", path_regex=None)
TIM_2025 = RequestedLocation(collection=None, path_glob="tim/2025/**", path_regex=None)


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
        ("adrian-slas", "Reaktionszeiten aus der Wissenssammlung adrian-slas"),
        ("adrian-slas", "aus den Wissenssammlungen invoices und adrian-slas"),
        ("adrian-slas", "aus der Dokumentensammlung adrian-slas"),
        ("adrian-slas", "aus der adrian-slas-Wissenssammlung"),
        ("adrian", "aus der Vektordatenbank adrian"),
        ("contrats", "les dates de la collection de connaissances contrats"),
        ("contrats", "les dates des collections de connaissances « contrats »"),
        ("contratti", "le date della raccolta di conoscenza contratti"),
        ("contratti", "le date delle raccolte di conoscenze contratti"),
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
        ("Hooli", "Protokolle der Generalversammlung Hooli"),
        ("Hooli", "die Ansammlung Hooli"),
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
    assert "Adrian Archiv / Rechnungen, Adrian Archiv / Quittungen" in refusal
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


@pytest.mark.parametrize(
    ("location", "message"),
    [
        (INVOICES, "Daten aus den Sammlungen Rechnungen und contracts"),
        (INVOICES, "Daten aus der Sammlung Adrian Archiv / Rechnungen und aus der Sammlung contracts"),
        (INVOICES, "dates from invoices and from the collection contracts"),
        (INVOICES, "Daten aus Rechnungen und aus der Sammlung contracts"),
        (INVOICES, "les dates de invoices et de la collection contracts"),
        (INVOICES, "le date da invoices e dalla raccolta contracts"),
        (TIM, "dates from the folder tim and the collection contracts"),
        (TIM, "Daten aus dem Ordner tim und der Sammlung contracts"),
        (TIM_2025, "dates from tim/2025 and the collection contracts"),
    ],
)
def test_a_known_place_the_wording_names_is_read_next_to_an_unknown_collection(
    location: RequestedLocation, message: str
):
    reading = _checked(_reading("contracts", locations=[location]), message)

    assert reading.refused_collections == ["contracts"]
    assert reading.locations == [location]
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None


@pytest.mark.parametrize(
    ("outside", "location", "message"),
    [
        ("contracts", INVOICES, "the number of all invoices from the collection contracts"),
        ("contracts", INVOICES, "all invoices and dates from the collection contracts"),
        ("tangdrive/invoices", INVOICES, "number of the invoices in tangdrive/invoices"),
        ("tangdrive/invoices", INVOICES, "totals from the tangdrive/invoices collection"),
        ("contracts", TIM, "contracts with tim from the collection contracts"),
        ("archive/tim", TIM, "dates from archive/tim"),
    ],
)
def test_a_known_place_only_the_model_named_is_not_read_instead(
    outside: str, location: RequestedLocation, message: str
):
    reading = _checked(_reading(outside, locations=[location]), message)

    assert reading.locations == []
    assert CollectionBoundary.refusal(reading, SCOPE, T) is not None


@pytest.mark.parametrize(("typed", "kept"), [("tim and contracts", True), ("archive/tim, contracts", False)])
def test_a_folder_typed_into_the_form_next_to_an_unknown_collection(typed: str, kept: bool):
    reading = CollectionBoundary.checked(_reading("contracts", locations=[TIM]), typed, typed, True, [], SCOPE, LISTING)

    assert reading.locations == ([TIM] if kept else [])


def test_an_unclear_name_goes_ahead_with_a_line_first_in_the_answer():
    reading = _checked(_reading("contracts"), "the amounts from contracts")

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    first = UnderstoodRequest.text(reading, SCOPE, False, T).split("\n")[1]
    assert first.startswith("- **Please check:** `contracts`")
    assert "Adrian Archiv / Rechnungen, Adrian Archiv / Quittungen" in first


@pytest.mark.parametrize(
    "name",
    [
        "invoices",
        "adrian/invoices",
        "adrian",
        "Rechnungen",
        "rechnungen",
        "Adrian Archiv",
        "adrian-archiv",
        "Adrian Archiv / Quittungen",
    ],
)
def test_a_name_in_scope_is_never_outside(name: str):
    reading = _checked(_reading(name), f"totals from the collection {name}")

    assert reading.outside_collections == []
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert CollectionBoundary.lines(reading, SCOPE, T) == []


@pytest.mark.parametrize("name", ["tim", "tim/2025", "net", "invoice-118382", "invoice-118382.pdf"])
def test_a_folder_or_file_in_scope_is_known_while_nothing_calls_it_a_collection(name: str):
    reading = _checked(_reading(name), f"totals from {name}")

    assert reading.outside_collections == []
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None


@pytest.mark.parametrize("name", ["tim", "tim/2025", "net", "invoice-118382"])
def test_a_collection_called_like_a_folder_or_file_in_scope_is_refused(name: str):
    folder = RequestedLocation(collection=None, path_glob=f"{name}/**", path_regex=None)

    reading = _checked(_reading(name, locations=[folder]), f"totals from the collection {name}")

    assert reading.refused_collections == [name]
    assert CollectionBoundary.refusal(reading, SCOPE, T) is not None


def test_a_folder_an_earlier_message_called_a_collection_is_reported_but_not_refused():
    conversation = "dates from the collection tim/2025\nthen the totals from tim/2025"

    reading = CollectionBoundary.checked(
        _reading("tim/2025"), "then the totals from tim/2025", conversation, False, [], SCOPE, LISTING
    )

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert len(CollectionBoundary.lines(reading, SCOPE, T)) == 1


def test_two_types_joined_by_a_slash_go_ahead_with_a_line():
    reading = _checked(_reading("contracts/invoices"), "totals of all contracts/invoices")

    assert CollectionBoundary.refusal(reading, SCOPE, T) is None
    assert len(CollectionBoundary.lines(reading, SCOPE, T)) == 1


def test_a_backtick_in_a_name_does_not_break_the_answer():
    reading = _checked(_reading("old`contracts"), "dates from the collection old`contracts")

    assert "`oldcontracts`" in (CollectionBoundary.refusal(reading, SCOPE, T) or "")


@pytest.mark.asyncio
async def test_a_year_folder_named_next_to_an_unknown_collection_stays_a_place():
    year = RequestedLocation(collection=None, path_glob="2025/**", path_regex=None)
    understood = _reading("contracts", locations=[year]).model_copy(
        update={"period_start": "2025-01-01", "period_end": "2025-12-31"}
    )

    reading = await _read(
        understood, "dates of 2025 from the folder 2025 and the collection contracts", widens_period_folders=True
    )

    assert reading.locations == [year]
    assert CollectionBoundary.refusal(reading, SCOPE, T) is None


@pytest.mark.parametrize(
    "message", ["collection" + " " * 5_000 + "x", "a" * 20_000, "collections " + "invoices, " * 1_000 + "x"]
)
def test_a_long_message_with_many_collections_is_checked_quickly(message: str):
    listed = [name for number in range(40) for name in (f"db/c{number}", f"c{number}", "invoices")]

    started = perf_counter()
    WrittenCollection.is_clear("contracts", message, listed)
    WrittenCollection.is_known_named("contracts", message, listed)

    assert perf_counter() - started < 5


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


@pytest.mark.parametrize(
    ("locale", "reason"),
    [
        ("de", "oder Sie dürfen es nicht lesen"),
        ("en", "or you may not read it"),
        ("fr", "ou vous n'êtes pas autorisé à le lire"),
        ("it", "oppure non siete autorizzati a leggerlo"),
    ],
)
def test_a_refused_reference_may_also_be_one_the_user_may_not_read(locale: str, reason: str):
    reference = KnowledgeReference(database="adrian", namespace="slas")
    scope = SCOPE.model_copy(update={"ignored": [reference]})

    refusal = CollectionBoundary.reference_refusal([reference], scope, AgentLocaleHandler(locale))

    assert refusal is not None
    assert reason in refusal
    assert "%{" not in refusal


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
