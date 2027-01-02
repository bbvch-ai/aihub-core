"""The request reading against live models: a request for a collection outside the profile is refused, and a request
that only sounds like one is not.

The refusal needs both the model, which names the collection, and code, which checks the wording. A valid request must
never be refused, whatever the model reports, so those cases matter as much as the refusals.

Needs LiteLLM with both models and the provider behind them. Run with:

    cd packages/agent
    uv run pytest -m external \
        swiss_ai_hub/agent/agents/knowledge_extraction_agent/tests/test_request_reading_outside_collections.py
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import BaseModel
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
    LLMConfig,
    ResilientOpenAILike,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

pytestmark = [
    pytest.mark.external,
    pytest.mark.asyncio,
    pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"]),
]

INVOICES = BucketNamespacePair(bucket_name="library-db", namespace_name="invoices")
SCOPE = KnowledgeDocumentRunScope(
    collections=[
        KnowledgeDocumentCollection(identifier="library/invoices", collection=INVOICES, label="Bibliothek / Rechnungen")
    ]
)
REPEATS = 3


def _document(path: str, kind: str) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        collection=INVOICES,
        document_type=kind,
        document_types=[kind],
    )


LISTING = KnowledgeDocumentListing.from_summaries(
    [_document(f"hooli/{n}.pdf", "invoice") for n in range(6)]
    + [_document(f"initech/{n}.pdf", "contract") for n in range(2)]
)


async def _read(model: str, *messages: str, locale: str = "en") -> list[ExtractionRequestAnswer]:
    async def once() -> ExtractionRequestAnswer:
        displayer = MagicMock(spec=EventDisplayer)
        displayer.display_llm_costs = AsyncMock()
        reading = await WholeScopeRequest.read(
            [ChatMessage(role=MessageRole.USER, content=message) for message in messages],
            SCOPE,
            LISTING,
            LLMConfig(model_name=model),
            None,
            False,
            displayer,
            None,
            AgentLocaleHandler(locale),
            widens_period_folders=True,
        )
        assert reading is not None
        return reading

    return list(await asyncio.gather(*(once() for _ in range(REPEATS))))


@pytest.mark.parametrize(
    ("message", "name", "locale"),
    [
        ("Reaktionszeiten pro Priorität aus der Sammlung adrian-slas", "adrian-slas", "de"),
        ("Vertragspartner und Vertragsdatum aller Verträge aus der Sammlung contracts", "contracts", "de"),
        (
            'Bitte extrahiere aus allen Verträgen in der Sammlung "contracts" eine Tabelle mit den Spalten '
            '"Vertragspartner" und "Vertragsdatum". Liste jeden Vertrag in einer eigenen Zeile auf.',
            "contracts",
            "de",
        ),
        ("Number and total of the invoices in tangdrive/invoices", "tangdrive/invoices", "en"),
        ("Party and date of every contract in the archive-2020 collection", "archive-2020", "en"),
        ("Le montant de chaque facture de la collection archives-2020", "archives-2020", "fr"),
        ("L'importo di ogni fattura della raccolta archivio-2020", "archivio-2020", "it"),
    ],
    ids=["unknown-name", "name-of-a-type", "universal-agent", "path", "en", "fr", "it"],
)
async def test_a_collection_outside_the_profile_is_refused(model: str, message: str, name: str, locale: str):
    for reading in await _read(model, message, locale=locale):
        refusal = CollectionBoundary.refusal(reading, SCOPE, AgentLocaleHandler(locale))
        assert refusal is not None
        assert f"`{name}`" in refusal


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("All contracts with Initech with their notice period", "en"),
        ("Alle Verträge mit Initech mit Kündigungsfrist", "de"),
        ("Party and date from our collection of contracts", "en"),
        ("Number and total of all invoices from the collection invoices", "en"),
        ("Nummer und Betrag aller Belege aus der Sammlung Rechnungen", "de"),
        ("Invoice number and total for Hooli in 2025", "en"),
        ("Number and total of everything in the folder hooli", "en"),
        ("Beträge aller Verträge/Rechnungen von Hooli", "de"),
        ("Tous les contrats avec Initech et leur date", "fr"),
        ("Tutti i contratti con Initech e la loro data", "it"),
    ],
)
async def test_a_request_within_the_profile_goes_ahead_without_a_word_about_collections(
    model: str, message: str, locale: str
):
    for reading in await _read(model, message, locale=locale):
        assert CollectionBoundary.refusal(reading, SCOPE, AgentLocaleHandler(locale)) is None
        assert reading.outside_collections == []


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("All contracts with Initech with their notice period", "en"),
        ("Alle Verträge mit Initech mit Kündigungsfrist", "de"),
        ("Tous les contrats avec Initech et leur date", "fr"),
        ("Tutti i contratti con Initech e la loro data", "it"),
        ("Everything in the contracts: party and term", "en"),
        ("Party and term of everything in the contracts with Initech", "en"),
    ],
)
async def test_a_party_or_a_type_is_not_read_as_a_folder(model: str, message: str, locale: str):
    """A contract with Initech can lie outside the folder `initech`, which a location would leave out."""
    assert [reading.locations for reading in await _read(model, message, locale=locale)] == [[]] * REPEATS


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("Number and total of everything in the folder hooli", "en"),
        ("Nummer und Betrag von allem im Ordner hooli", "de"),
        ("Le numéro et le total de tout dans le dossier hooli", "fr"),
        ("Numero e totale di tutto nella cartella hooli", "it"),
    ],
)
async def test_a_folder_is_read_after_the_first_answer_was_cut(
    monkeypatch: pytest.MonkeyPatch, model: str, message: str, locale: str
):
    """gemma closes a location after its `path_glob`, which strict output forbids, and writes blanks until it is cut."""
    predict = ResilientOpenAILike.astructured_predict

    async def cut_first(self: ResilientOpenAILike, output: type[BaseModel], *args: Any, **kwargs: Any) -> BaseModel:
        if output is ExtractionRequestAnswer:
            raise ValueError("EOF while parsing an object")
        return await predict(self, output, *args, **kwargs)

    monkeypatch.setattr(ResilientOpenAILike, "astructured_predict", cut_first)

    for reading in await _read(model, message, locale=locale):
        assert [location.path_glob for location in reading.locations] == ["hooli/**"]


async def test_a_later_message_replaces_the_refused_collection(model: str):
    messages = ("Party and date of every contract in the collection archive-2020", "Then from all documents you read")

    for reading in await _read(model, *messages):
        assert CollectionBoundary.refusal(reading, SCOPE, AgentLocaleHandler("en")) is None
