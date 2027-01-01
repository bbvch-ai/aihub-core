"""The request reading against live models: the kind of document a request or a profile's instructions name.

"All rental agreements" was read as every contract: the type was kept and the kind lost, in the message and in the
instructions alike. A type itself ("all invoices") is no kind and must not become a condition.

Needs LiteLLM with both models and the provider behind them. Run with:

    cd packages/agent
    uv run pytest -m external \
        swiss_ai_hub/agent/agents/knowledge_extraction_agent/tests/test_request_reading_document_kind.py
"""

import pytest

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.tests.test_request_reading_profile_conditions import _read
from swiss_ai_hub.agent.capabilities.record_extraction.profile_boundary import ProfileBoundary
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

pytestmark = [
    pytest.mark.external,
    pytest.mark.asyncio,
    pytest.mark.parametrize("model", ["text-generation/gemma-4-31B-it", "text-generation/Kimi-K2.6"]),
]

HOSTING = "This profile reads only hosting agreements."


@pytest.mark.parametrize(
    ("message", "kind", "condition", "locale"),
    [
        ("Parties and term of all transportation agreements.", "transportation", "", "en"),
        ("Parties and governing law of all collaboration agreements", "collaboration", "", "en"),
        ("List all joint filing agreements with their filing date", "joint filing", "", "en"),
        ("All license agreements with Hooli: parties, start date", "license", "hooli", "en"),
        ("Parteien und Laufzeit aller Mietverträge", "mietvertr", "", "de"),
        ("Parties et durée de tous les contrats de transport", "transport", "", "fr"),
        ("Parti e durata di tutti i contratti di locazione", "locazione", "", "it"),
    ],
)
async def test_the_kind_the_message_names_is_kept(model: str, message: str, kind: str, condition: str, locale: str):
    for reading in await _read(model, message, "", locale):
        assert kind in " ".join(reading.bounded_kinds).lower()
        assert condition in (reading.document_condition or "").lower()


@pytest.mark.parametrize(
    ("message", "locale"),
    [
        ("Number, date and amount of all invoices", "en"),
        ("Parties and term of all contracts", "en"),
        ("Parties of all agreements", "en"),
        ("What did hosting cost on the 2025 invoices?", "en"),
        ("Nummer, Datum und Betrag aller Rechnungen", "de"),
        ("Numéro, date et montant de toutes les factures", "fr"),
        ("Parti e durata di tutti i contratti", "it"),
    ],
)
async def test_a_type_alone_is_no_kind(model: str, message: str, locale: str):
    for reading in await _read(model, message, "", locale):
        assert reading.bounded_kinds == []
        assert reading.document_condition is None


@pytest.mark.parametrize("message", ["Parties of all agreements", "Parties of all contracts with Hooli"])
async def test_the_kind_in_the_instructions_holds_for_a_request_that_fits(model: str, message: str):
    for reading in await _read(model, message, HOSTING):
        assert [kind.lower() for kind in reading.bounded_kinds] == ["hosting agreements"]
        assert ProfileBoundary.refusal(reading, AgentLocaleHandler("en")) is None


async def test_a_request_for_another_kind_than_the_instructions_allow_is_refused(model: str):
    for reading in await _read(model, "Parties of all transportation agreements", HOSTING):
        refusal = (ProfileBoundary.refusal(reading, AgentLocaleHandler("en")) or "").lower()
        assert "hosting agreements" in refusal
        assert "transportation agreements" in refusal


@pytest.mark.parametrize(
    ("instructions", "message"),
    [
        ("This profile reads only leases.", "Parties of all rental agreements"),
        ("This profile reads only NDAs.", "Parties of all confidentiality agreements"),
        (HOSTING, "Parties of all web hosting contracts"),
    ],
)
async def test_another_word_for_the_kind_the_instructions_allow_goes_ahead(model: str, instructions: str, message: str):
    """Kimi called each of them a conflict, so what the profile allows was refused."""
    for reading in await _read(model, message, instructions):
        assert reading.profile_condition is not None
        assert reading.profile_condition.kind_condition
        assert ProfileBoundary.refusal(reading, AgentLocaleHandler("en")) is None


@pytest.mark.parametrize("instructions", ["This profile reads only contracts.", "Only the contracts with Hooli."])
async def test_a_kind_the_instructions_say_nothing_about_goes_ahead(model: str, instructions: str):
    for reading in await _read(model, "Parties of all rental agreements", instructions):
        assert [kind.lower() for kind in reading.bounded_kinds] == ["rental agreements"]
        assert ProfileBoundary.refusal(reading, AgentLocaleHandler("en")) is None
