"""Staan's real API, through `STAAN_API_KEY` from the environment (the repository's `.env`, the CI secret). These pin
the response shape and the error mapping the agents' web search relies on, which the unit tests only fake."""

import pytest
from pydantic import SecretStr

from swiss_ai_hub.core.infrastructure.staan.staan_client import StaanClient
from swiss_ai_hub.core.infrastructure.staan.staan_market import StaanMarket
from swiss_ai_hub.core.infrastructure.staan.staan_settings import StaanSettings
from swiss_ai_hub.core.infrastructure.staan.staan_unavailable_error import StaanUnavailableError

pytestmark = [pytest.mark.integration, pytest.mark.external, pytest.mark.asyncio]

MIN_PAGE_CHARACTERS = 200


@pytest.fixture
def settings() -> StaanSettings:
    settings = StaanSettings()
    assert settings.is_configured, "set STAAN_API_KEY to run the live Staan tests"
    return settings


async def test_a_search_returns_hits_with_the_pages_they_lead_to(settings: StaanSettings):
    results = await StaanClient(settings).search("Schweizerische Bundesbahnen", StaanMarket.DE_DE, max_results=5)

    assert 0 < len(results) <= 5
    assert all(result.url.startswith(("http://", "https://")) for result in results)
    assert any(len(result.content or "") >= MIN_PAGE_CHARACTERS for result in results)


async def test_a_refused_key_reads_as_staan_being_unavailable():
    """Needs no key of its own, so it also tells a missing CI secret apart from Staan being unreachable."""
    refused = StaanSettings(API_KEY=SecretStr("not-a-staan-key"))

    with pytest.raises(StaanUnavailableError) as raised:
        await StaanClient(refused).search("Zürich")

    assert raised.value.reason.startswith("HTTP 401")
