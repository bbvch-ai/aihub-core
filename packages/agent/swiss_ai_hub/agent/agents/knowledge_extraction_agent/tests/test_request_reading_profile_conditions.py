"""The request reading against live models: the condition in a profile's instructions holds for every request, whatever
the message says, and a message that contradicts it is refused, while one that fits within it is not.

Both models of the agent's template are read with, since they fail differently: next to a message naming another
supplier, Kimi drops the profile's supplier and Gemma lists both.

Needs LiteLLM with both models and the provider behind them. Run with:

    cd packages/agent
    uv run pytest -m external \
        swiss_ai_hub/agent/agents/knowledge_extraction_agent/tests/test_request_reading_profile_conditions.py
"""

import asyncio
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

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.profile_instruction_config import ProfileInstructionConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

pytestmark = [
    pytest.mark.external,
    pytest.mark.asyncio,
    pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"]),
]

LEGAL = BucketNamespacePair(bucket_name="legal-db", namespace_name="documents")
SCOPE = KnowledgeDocumentRunScope(
    collections=[KnowledgeDocumentCollection(identifier="legal/documents", collection=LEGAL, label="Documents")]
)
REPEATS = 3
ONLY_STEPPING_STONE = "Dieses Profil liest nur Rechnungen von stepping stone AG"


def _document(path: str, kind: str) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
        collection=LEGAL,
        document_type=kind,
        document_types=[kind],
    )


LISTING = KnowledgeDocumentListing.from_summaries(
    [_document(f"contracts/2024/{n}.pdf", "contract") for n in range(4)]
    + [_document(f"invoices/2025/{n}.pdf", "invoice") for n in range(4)]
)


async def _read(model: str, message: str, instructions: str, locale: str = "en") -> list[ExtractionRequestAnswer]:
    async def once() -> ExtractionRequestAnswer:
        displayer = MagicMock(spec=EventDisplayer)
        displayer.display_llm_costs = AsyncMock()
        reading = await WholeScopeRequest.read(
            [ChatMessage(role=MessageRole.USER, content=message)],
            SCOPE,
            LISTING,
            LLMConfig(model_name=model),
            instructions,
            False,
            displayer,
            None,
            AgentLocaleHandler(locale),
        )
        assert reading is not None
        return reading

    return list(await asyncio.gather(*(once() for _ in range(REPEATS))))


@pytest.mark.parametrize(
    ("instructions", "message", "allowed", "requested", "locale"),
    [
        (
            ONLY_STEPPING_STONE,
            "Rechnungsnummer und Betrag aller Rechnungen von Net Solutions",
            "stepping stone",
            "net solutions",
            "en",
        ),
        (
            ONLY_STEPPING_STONE,
            "Rechnungsnummer und Betrag aller Rechnungen von Net Solutions",
            "stepping stone",
            "net solutions",
            "de",
        ),
        (
            "Only the contracts with Hooli.",
            "All contracts with Initech with their notice period",
            "hooli",
            "initech",
            "en",
        ),
        (
            "Seulement les contrats avec Hooli.",
            "Tous les contrats avec Initech et leur délai de résiliation",
            "hooli",
            "initech",
            "fr",
        ),
        (
            "Solo i contratti con Hooli.",
            "Tutti i contratti con Initech con il termine di disdetta",
            "hooli",
            "initech",
            "it",
        ),
    ],
    ids=["issue-609", "issue-609-de", "en", "fr", "it"],
)
async def test_a_request_contradicting_the_profile_keeps_its_condition_and_is_refused(
    model: str, instructions: str, message: str, allowed: str, requested: str, locale: str
):
    t = AgentLocaleHandler(locale)
    for reading in await _read(model, message, instructions, locale):
        assert allowed in (reading.bounded_document_condition(t) or "").lower()
        refusal = (ProfileBoundary.refusal(reading, t) or "").lower()
        assert allowed in refusal
        assert requested in refusal


@pytest.mark.parametrize(
    "instructions",
    [
        "Only the contracts with Hooli.",
        "Leave out every contract with another supplier than Hooli.",
        "This profile is about our contracts with Hooli AG.",
    ],
)
@pytest.mark.parametrize(
    "message",
    [
        "List all contracts with their start date and notice period.",
        "Contracts with Hooli with their notice period.",
        "Contracts signed in 2024 with a value above CHF 10'000, with their notice period.",
        "Only the signed versions of the contracts, with their signing city.",
    ],
    ids=["no-condition", "same-party", "period-and-amount", "status"],
)
async def test_a_request_within_the_profile_goes_ahead_with_its_condition(model: str, instructions: str, message: str):
    t = AgentLocaleHandler("en")
    for reading in await _read(model, message, instructions):
        assert "hooli" in (reading.bounded_document_condition(t) or "").lower()
        assert ProfileBoundary.refusal(reading, t) is None


async def test_the_users_own_condition_is_kept_beside_the_profiles(model: str):
    t = AgentLocaleHandler("en")
    for reading in await _read(
        model, "Contracts signed in 2024 under Swiss law, with their notice period.", "Only the contracts with Hooli."
    ):
        condition = (reading.bounded_document_condition(t) or "").lower()
        assert "hooli" in condition
        assert "swiss" in f"{condition} {reading.bounded_filter}".lower()
        assert (reading.period_start, reading.period_end) == ("2024-01-01", "2024-12-31")


@pytest.mark.parametrize(
    "instructions",
    [
        "Write every date as YYYY-MM-DD and keep the supplier names as the documents write them.",
        "Contract numbers start with C-. Contracts are filed by year.",
        ProfileInstructionConfig().prompt.in_locale("en"),
    ],
    ids=["format", "naming", "default"],
)
async def test_guidance_on_how_to_work_is_not_a_condition(model: str, instructions: str):
    t = AgentLocaleHandler("en")
    for reading in await _read(model, "List all contracts with Initech with their start date.", instructions):
        assert reading.profile_condition is not None
        assert reading.profile_condition.is_empty, reading.profile_condition
        assert ProfileBoundary.refusal(reading, t) is None
