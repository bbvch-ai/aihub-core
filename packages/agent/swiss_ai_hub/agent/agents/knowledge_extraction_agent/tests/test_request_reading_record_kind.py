"""The request reading against live models: what one row of the table stands for.

General column names such as number, date and amount fit an invoice and its line items alike, so the extraction depends
on this answer to keep an invoice in one row, and to still list the lines when the user asks for them.

Needs LiteLLM with both models and the provider behind them. Run with:

    cd packages/agent
    uv run pytest -m external \
        swiss_ai_hub/agent/agents/knowledge_extraction_agent/tests/test_request_reading_record_kind.py
"""

import asyncio
import re
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
    LLMConfig,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

pytestmark = [
    pytest.mark.external,
    pytest.mark.asyncio,
    pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"]),
]

LIBRARY = BucketNamespacePair(bucket_name="library-db", namespace_name="papers")
SCOPE = KnowledgeDocumentRunScope(
    collections=[KnowledgeDocumentCollection(identifier="library/papers", collection=LIBRARY, label="Library / Papers")]
)
REPEATS = 3
INVOICE = r"^(invoice|rechnung|facture|fattura|supplier invoice)$"
PART = r"line|item|position|posten|ligne|posizione|riga|hardware|artikel|article"


def _document(path: str, kind: str) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        collection=LIBRARY,
        document_type=kind,
        document_types=[kind],
    )


LISTING = KnowledgeDocumentListing.from_summaries(
    [_document(f"hooli/{n}.pdf", "invoice") for n in range(6)]
    + [_document(f"initech/{n}.pdf", "contract") for n in range(2)]
)


async def _read(model: str, *messages: str, locale: str, columns: str | None = None) -> list[ExtractionRequestAnswer]:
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
            profile_columns=columns,
        )
        assert reading is not None
        return reading

    return list(await asyncio.gather(*(once() for _ in range(REPEATS))))


def _kinds(readings: list[ExtractionRequestAnswer]) -> list[str]:
    return [(reading.record_kind or "").casefold() for reading in readings]


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("Nummer, Datum und Betrag aller Rechnungen von Hooli", "de"),
        ("Rechnungsnummer, Rechnungsdatum und Rechnungsbetrag aller Rechnungen von Hooli", "de"),
        ("Number, date and amount of all invoices from Hooli", "en"),
        ("What is the total of all invoices from Hooli in 2025?", "en"),
        ("Numéro, date et montant de toutes les factures de Hooli", "fr"),
        ("Numero, data e importo di tutte le fatture di Hooli", "it"),
    ],
)
async def test_whole_documents_give_one_row_each(model: str, message: str, locale: str) -> None:
    kinds = _kinds(await _read(model, message, locale=locale))

    assert all(re.search(INVOICE, kind) for kind in kinds), kinds


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("Jede Position der Rechnungen von Hooli mit Nummer, Datum und Betrag", "de"),
        ("Artikel, Menge und Einzelpreis aus den Rechnungen von Hooli", "de"),
        ("List every position of the invoice R-4711 with description, quantity, unit price and amount", "en"),
        ("All hardware items on the 2025 invoices from Hooli with their price", "en"),
        ("Chaque position des factures de Hooli avec montant", "fr"),
        ("Ogni posizione delle fatture di Hooli con importo", "it"),
    ],
)
async def test_parts_the_user_asks_for_give_one_row_each(model: str, message: str, locale: str) -> None:
    kinds = _kinds(await _read(model, message, locale=locale))

    assert all(re.search(PART, kind) for kind in kinds), kinds


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("How much did Managed Backup cost on all Hooli invoices of 2025?", "en"),
        ("Was hat Managed Backup auf den Rechnungen von Hooli 2025 gekostet?", "de"),
        ("Betrag für Object Storage pro Rechnung von Hooli im Jahr 2025", "de"),
        ("Combien a coûté Managed Backup sur les factures de Hooli en 2025 ?", "fr"),
        ("Quanto è costato Managed Backup sulle fatture di Hooli nel 2025?", "it"),
    ],
)
async def test_the_cost_of_one_product_is_that_of_its_lines(model: str, message: str, locale: str) -> None:
    readings = await _read(model, message, locale=locale)

    assert all(re.search(PART, kind) for kind in _kinds(readings)), _kinds(readings)
    assert all(re.search("backup|storage", (reading.instructions or "").casefold()) for reading in readings)


async def test_a_follow_up_for_the_parts_changes_what_a_row_stands_for(model: str) -> None:
    kinds = _kinds(
        await _read(
            model,
            "Number, date and amount of all invoices from Hooli",
            "Now the line items of these invoices with description and amount",
            locale="en",
        )
    )

    assert all(re.search(PART, kind) for kind in kinds), kinds


async def test_the_profiles_columns_of_a_document_keep_its_rows_whole(model: str) -> None:
    columns = "Date, Reference number, Issuer, Total amount, Currency"
    kinds = _kinds(await _read(model, "Alle Rechnungen von Hooli", locale="de", columns=columns))

    assert all(re.search(INVOICE, kind) for kind in kinds), kinds
