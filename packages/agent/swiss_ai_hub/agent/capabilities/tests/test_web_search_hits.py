"""Where a search's hits come from: Staan when the deployment has a key, SearXNG otherwise, and SearXNG again for the
queries Staan cannot answer, so a spent credit or an outage costs quality, never the answer."""

from datetime import date
from json import JSONDecodeError
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import SecretStr
from swiss_ai_hub.core.infrastructure import (
    SearxngAnswer,
    SearxngLanguage,
    SearxngResult,
    StaanMarket,
    StaanResult,
    StaanSettings,
    StaanUnavailableError,
)

from swiss_ai_hub.agent.capabilities.web_search.web_search_config import WebSearchConfig
from swiss_ai_hub.agent.capabilities.web_search.web_search_hit import WebSearchHit
from swiss_ai_hub.agent.capabilities.web_search.web_search_hits import WebSearchHits

pytestmark = pytest.mark.asyncio

MODULE = "swiss_ai_hub.agent.capabilities.web_search.web_search_hits"
CONFIG = WebSearchConfig(max_results=3)
WITH_STAAN = StaanSettings(API_KEY=SecretStr("sk-test"))
WITHOUT_STAAN = StaanSettings(API_KEY=None)


def _staan(name: str) -> StaanResult:
    return StaanResult(url=f"https://{name}.example", title=name.title(), snippet=f"About {name}.")


def _searxng(name: str) -> SearxngResult:
    return SearxngResult(url=f"https://{name}.example", title=name.title(), content=f"About {name}.", engine="brave")


async def _search(
    queries: list[str],
    settings: StaanSettings,
    staan: dict[str, list[StaanResult] | Exception] | StaanUnavailableError,
    searxng: dict[str, list[SearxngResult] | Exception] | Exception,
    unresponsive_engines: list[str] | None = None,
    config: WebSearchConfig = CONFIG,
    locale: str = "en",
) -> tuple[WebSearchHits, AsyncMock, AsyncMock]:
    def staan_answer(query: str, **_: object) -> list[StaanResult]:
        if isinstance(staan, StaanUnavailableError):
            raise staan
        answer = staan.get(query, [])
        if isinstance(answer, Exception):
            raise answer
        return answer

    def searxng_answer(query: str, **_: object) -> SearxngAnswer:
        if isinstance(searxng, Exception):
            raise searxng
        answer = searxng.get(query, [])
        if isinstance(answer, Exception):
            raise answer
        return SearxngAnswer(results=answer, unresponsive_engines=unresponsive_engines or [])

    staan_search = AsyncMock(side_effect=staan_answer)
    searxng_search = AsyncMock(side_effect=searxng_answer)
    with (
        patch(f"{MODULE}.StaanSettings", return_value=settings),
        patch(f"{MODULE}.StaanClient") as staan_client,
        patch(f"{MODULE}.SearxngClient") as searxng_client,
    ):
        staan_client.return_value.search = staan_search
        searxng_client.return_value.search = searxng_search
        found = await WebSearchHits.search(queries, config, locale)
    return found, staan_search, searxng_search


async def test_without_a_key_only_searxng_is_asked():
    found, staan_search, _ = await _search(["news"], WITHOUT_STAAN, {}, {"news": [_searxng("a")]})

    staan_search.assert_not_awaited()
    assert [hit.engine for hit in found.hits] == ["brave"]
    assert not found.fell_back


async def test_with_a_key_staan_answers_and_searxng_is_not_asked():
    found, _, searxng_search = await _search(["news"], WITH_STAAN, {"news": [_staan("a"), _staan("b")]}, {})

    searxng_search.assert_not_awaited()
    assert [(hit.url, hit.engine, hit.snippet) for hit in found.hits] == [
        ("https://a.example", "staan", "About a."),
        ("https://b.example", "staan", "About b."),
    ]
    assert (found.unresponsive_engines, found.fell_back) == ([], False)


async def test_staan_hits_of_several_queries_are_taken_in_turns_each_site_once():
    staan = {"one": [_staan("a"), _staan("b"), _staan("c")], "two": [_staan("a"), _staan("d")]}

    found, _, _ = await _search(["one", "two"], WITH_STAAN, staan, {})

    assert [hit.url for hit in found.hits] == ["https://a.example", "https://b.example", "https://d.example"]


async def test_when_staan_cannot_answer_searxng_does_and_the_reason_is_kept():
    refused = StaanUnavailableError("HTTP 402 INSUFFICIENT_CREDITS")

    found, _, searxng_search = await _search(
        ["news"], WITH_STAAN, refused, {"news": [_searxng("a")]}, unresponsive_engines=["duckduckgo: CAPTCHA"]
    )

    searxng_search.assert_awaited_once()
    assert [hit.url for hit in found.hits] == ["https://a.example"]
    assert found.unresponsive_engines == ["staan: HTTP 402 INSUFFICIENT_CREDITS", "duckduckgo: CAPTCHA"]
    assert found.fell_back


async def test_only_the_query_staan_refused_runs_on_searxng():
    """Staan's answers to the other queries were paid for, so one failed query must not cost them."""
    staan = {"one": [_staan("a"), _staan("b")], "two": StaanUnavailableError("no answer within 10 s")}

    found, _, searxng_search = await _search(["one", "two"], WITH_STAAN, staan, {"two": [_searxng("c")]})

    assert [call.args[0] for call in searxng_search.await_args_list] == ["two"]
    assert [(hit.url, hit.engine) for hit in found.hits] == [
        ("https://a.example", "staan"),
        ("https://c.example", "brave"),
        ("https://b.example", "staan"),
    ]
    assert found.unresponsive_engines == ["staan: no answer within 10 s"]
    assert not found.fell_back


async def test_the_same_refusal_of_every_query_is_named_once():
    refused = StaanUnavailableError("HTTP 401 INVALID_CREDENTIALS")

    found, _, _ = await _search(["one", "two"], WITH_STAAN, refused, {"one": [_searxng("a")]})

    assert found.unresponsive_engines == ["staan: HTTP 401 INVALID_CREDENTIALS"]
    assert found.fell_back


@pytest.mark.parametrize("failure", [httpx.ConnectError("searxng down"), JSONDecodeError("a login page", "<html>", 0)])
async def test_staans_answers_stay_when_searxng_cannot_answer_the_rest(failure: Exception):
    staan = {"one": [_staan("a")], "two": StaanUnavailableError("HTTP 503")}

    found, _, _ = await _search(["one", "two"], WITH_STAAN, staan, failure)

    assert [hit.url for hit in found.hits] == ["https://a.example"]
    assert found.unresponsive_engines == ["staan: HTTP 503", f"searxng: {type(failure).__name__}"]
    assert found.unanswered == ["two"]


@pytest.mark.parametrize("settings", [WITH_STAAN, WITHOUT_STAAN])
async def test_a_query_searxng_fails_on_does_not_cost_the_others_their_answers(settings: StaanSettings):
    searxng = {"one": [_searxng("a")], "two": httpx.ReadTimeout("slow")}

    found, _, _ = await _search(["one", "two"], settings, StaanUnavailableError("HTTP 429"), searxng)

    assert [hit.url for hit in found.hits] == ["https://a.example"]
    assert found.unanswered == ["two"]
    assert found.unresponsive_engines[-1] == "searxng: ReadTimeout"


async def test_a_query_every_engine_refused_counts_as_unanswered_beside_staans_answers():
    """SearXNG answers 200 with no hits when its engines refuse, so only the refusing engines show the failure."""
    staan = {"one": [_staan("a")], "two": StaanUnavailableError("no answer within 10 s")}

    found, _, _ = await _search(["one", "two"], WITH_STAAN, staan, {}, unresponsive_engines=["duckduckgo: CAPTCHA"])

    assert [hit.url for hit in found.hits] == ["https://a.example"]
    assert found.unanswered == ["two"]


@pytest.mark.parametrize("settings", [WITH_STAAN, WITHOUT_STAAN])
async def test_when_the_engines_refused_every_query_all_are_unanswered(settings: StaanSettings):
    """The user is not told of results from the backup search either, since it gave none."""
    refused = StaanUnavailableError("HTTP 402 INSUFFICIENT_CREDITS")

    found, _, _ = await _search(["one", "two"], settings, refused, {}, unresponsive_engines=["duckduckgo: CAPTCHA"])

    assert (found.hits, found.unanswered, found.fell_back) == ([], ["one", "two"], False)


async def test_an_engine_that_refused_does_not_hide_another_engines_hits():
    found, _, _ = await _search(
        ["one"], WITHOUT_STAAN, {}, {"one": [_searxng("a")]}, unresponsive_engines=["duckduckgo: CAPTCHA"]
    )

    assert [hit.url for hit in found.hits] == ["https://a.example"]
    assert found.unanswered == []


async def test_a_hit_with_an_overlong_address_is_left_out():
    long = StaanResult(url="https://a.example/" + "x" * 1_000)

    found, _, _ = await _search(["one"], WITH_STAAN, {"one": [long, _staan("b")]}, {})

    assert [hit.url for hit in found.hits] == ["https://b.example"]


async def test_when_neither_provider_answers_the_search_fails():
    refused, down = StaanUnavailableError("HTTP 503"), httpx.ConnectError("searxng down")

    with pytest.raises(httpx.ConnectError):
        await _search(["one"], WITH_STAAN, refused, down)


async def test_a_fault_that_is_not_staan_refusing_is_not_hidden():
    staan, searxng = {"one": RuntimeError("a bug")}, {"one": [_searxng("a")]}

    with pytest.raises(RuntimeError):
        await _search(["one"], WITH_STAAN, staan, searxng)


async def test_a_staan_answer_without_hits_is_an_empty_search_not_a_failure():
    found, _, searxng_search = await _search(["nothing"], WITH_STAAN, {}, {"nothing": [_searxng("a")]})

    searxng_search.assert_not_awaited()
    assert (found.hits, found.fell_back) == ([], False)


@pytest.mark.parametrize(
    ("language", "locale", "market"),
    [
        (SearxngLanguage.AUTO, "de", StaanMarket.DE_DE),
        (SearxngLanguage.AUTO, "en", StaanMarket.EN_GB),
        (SearxngLanguage.FR, "de", StaanMarket.FR_FR),
        (SearxngLanguage.AUTO, "it", StaanMarket.EN_GB),
        (SearxngLanguage.IT, "de", StaanMarket.EN_GB),
        (SearxngLanguage.AUTO, "es", None),
    ],
)
async def test_staan_ranks_for_the_profiles_language_or_else_the_users(
    language: SearxngLanguage, locale: str, market: StaanMarket | None
):
    """Staan ranks for `fr-fr` when told no market, so a profile asking for any language gets the user's."""
    config = WebSearchConfig(max_results=3, language=language)

    _, staan_search, _ = await _search(["news"], WITH_STAAN, {}, {}, config=config, locale=locale)

    assert staan_search.await_args.kwargs["market"] == market


@pytest.mark.parametrize(("content", "has_page"), [("x" * 24, False), (" x" * 25, True), ("Accept cookies", False)])
async def test_a_staan_page_counts_as_read_only_with_enough_text(content: str, has_page: bool):
    """A page Staan barely read, such as a cookie banner, still goes through the browser."""
    hit = WebSearchHit.from_staan(StaanResult(url="https://a.example", content=content))

    assert hit.has_page is has_page
    assert hit.engine == "staan"


async def test_a_staan_hit_keeps_its_passages_and_its_publication_date():
    result = StaanResult(url="https://a.example", extra_snippets=["Best.", "Second."], published_on=date(2026, 10, 28))

    hit = WebSearchHit.from_staan(result)

    assert hit.passages == ["Best.", "Second."]
    assert hit.record_fields == {"published_at": "2026-10-28"}
