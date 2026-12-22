"""The request reading against a live model: a condition in the profile's instructions is applied to every request as
if the user had written it, whatever its wording, and together with a condition the user adds; guidance on how to work
is not taken for a condition.

Needs LiteLLM with `text-generation/gemma-4-31B-it` and the provider behind it. Run with:

    cd packages/agent
    uv run pytest -m external \
        swiss_ai_hub/agent/agents/knowledge_extraction_agent/tests/test_request_reading_profile_conditions.py
"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import BucketNamespacePair, LLMConfig

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

pytestmark = pytest.mark.external

MODEL = "text-generation/gemma-4-31B-it"
LEGAL = BucketNamespacePair(bucket_name="legal-db", namespace_name="contracts")
SCOPE = KnowledgeDocumentRunScope(
    collections=[KnowledgeDocumentCollection(identifier="legal/contracts", collection=LEGAL, label="Contracts")]
)
FACETS = ["**By folder:** contracts (24)", "**By year in the path:** 2023 (9), 2024 (15)"]
REPEATS = 3


async def _read(message: str, profile_instructions: str, locale: str = "en") -> ExtractionRequestAnswer:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_llm_costs = AsyncMock()
    reading = await ExtractionRequestReading.ask(
        [ChatMessage(role=MessageRole.USER, content=message)],
        SCOPE,
        FACETS,
        profile_instructions,
        False,
        LLMConfig(model_name=MODEL),
        displayer,
        None,
        AgentLocaleHandler(locale),
    )
    assert reading is not None
    return reading


def _conditions(reading: ExtractionRequestAnswer) -> str:
    attributes = " ".join(str(condition) for condition in reading.attribute_conditions)
    return f"{reading.document_condition or ''} {attributes} {reading.instructions or ''}".lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "profile_instructions",
    [
        "Only the contracts with Hooli.",
        "Leave out every contract with another supplier than Hooli.",
        "This profile is about our contracts with Hooli AG.",
    ],
)
async def test_a_condition_in_the_profile_applies_to_every_reading(profile_instructions: str):
    for _ in range(REPEATS):
        reading = await _read("List all contracts with their start date and notice period.", profile_instructions)

        assert "hooli" in _conditions(reading), profile_instructions


@pytest.mark.asyncio
async def test_the_users_own_condition_is_kept_beside_the_profiles():
    reading = await _read("Contracts signed in 2024 with their notice period.", "Only the contracts with Hooli.")

    assert "hooli" in _conditions(reading)
    assert (reading.period_start, reading.period_end) == ("2024-01-01", "2024-12-31")


@pytest.mark.asyncio
async def test_a_condition_in_a_german_profile_applies_too():
    reading = await _read(
        "Liste alle Verträge mit Beginn und Kündigungsfrist.", "Nur die Verträge mit Hooli.", locale="de"
    )

    assert "hooli" in _conditions(reading)


@pytest.mark.asyncio
async def test_guidance_on_how_to_work_is_not_a_condition():
    reading = await _read(
        "List all contracts with their start date.",
        "Write every date as YYYY-MM-DD and keep the supplier names as the documents write them.",
    )

    assert reading.document_condition is None
    assert not reading.attribute_conditions
