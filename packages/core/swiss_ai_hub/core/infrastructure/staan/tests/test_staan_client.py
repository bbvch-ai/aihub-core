"""How agents' searches reach Staan: the AI mode with each page as markdown, and every failure as one error a caller
can fall back on."""

import asyncio
from datetime import date
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from swiss_ai_hub.core.infrastructure.staan import staan_client
from swiss_ai_hub.core.infrastructure.staan.staan_client import StaanClient
from swiss_ai_hub.core.infrastructure.staan.staan_market import StaanMarket
from swiss_ai_hub.core.infrastructure.staan.staan_result import StaanResult
from swiss_ai_hub.core.infrastructure.staan.staan_settings import StaanSettings
from swiss_ai_hub.core.infrastructure.staan.staan_unavailable_error import StaanUnavailableError

pytestmark = pytest.mark.unit

API_KEY = "sk-test-staan-key"

HITS = [
    {
        "title": "Vector Database Comparison",
        "url": "https://a.example/vector-databases",
        "snippet": "Compare Pinecone, Weaviate and Chroma.",
        "extra_snippets": [{"chunk": "Vector databases store embeddings.", "score": 0.99}, {"score": 0.5}],
        "full_content": {"text": "# Vector databases\n\nChoosing one matters.", "format": "markdown", "length": 41},
    },
    {"title": "No page", "url": "https://b.example", "snippet": "Only a snippet.", "full_content": {"text": ""}},
    {"title": "No link", "url": ""},
    {"title": "A script", "url": "javascript:alert(1)"},
    {"url": "https://c.example", "title": None, "snippet": None},
]


class RecordedCalls:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.client_options: list[dict[str, Any]] = []


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> RecordedCalls:
    recorded = RecordedCalls()

    async def respond(request: httpx.Request) -> httpx.Response:
        recorded.requests.append(request)
        match request.url.params["q"]:
            case "refused":
                return httpx.Response(401, json={"code": "INVALID_CREDENTIALS", "message": "Unknown API key"})
            case "overloaded":
                return httpx.Response(503, text="Service Unavailable")
            case "trickling":
                await asyncio.sleep(5)
            case "corrupt":
                raise httpx.DecodingError("not gzip", request=request)
            case "slow":
                raise httpx.ReadTimeout("timed out", request=request)
            case "empty":
                return httpx.Response(200, json={"search_id": "e", "query": {"q": "empty"}})
            case "no web":
                return httpx.Response(200, json={"search_id": "n", "web": None})
            case "html":
                return httpx.Response(200, text="<html>Proxy login</html>", headers={"content-type": "text/html"})
            case "list":
                return httpx.Response(200, json=["not", "an", "object"])
            case "broken refusal":
                return httpx.Response(502, text="{not json", headers={"content-type": "application/json"})
        return httpx.Response(200, json={"search_id": "s", "query": {"q": "x"}, "web": {"results": HITS}})

    real_client = httpx.AsyncClient

    def client(**kwargs: Any) -> httpx.AsyncClient:
        recorded.client_options.append(dict(kwargs))
        kwargs.pop("proxy", None)
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(staan_client.httpx, "AsyncClient", client)
    return recorded


def _client(api_key: str | None = API_KEY, proxy_url: str | None = None) -> StaanClient:
    key = SecretStr(api_key) if api_key is not None else None
    return StaanClient(StaanSettings(API_KEY=key, BASE_URL="https://api.staan.test", PROXY_URL=proxy_url))


@pytest.mark.asyncio
async def test_asks_for_the_ai_mode_with_each_page_as_markdown(calls: RecordedCalls) -> None:
    await _client().search("vector database comparison", market=StaanMarket.DE_DE)

    request = calls.requests[0]
    assert request.url.path == "/v2/search/web"
    assert request.headers["Authorization"] == f"Bearer {API_KEY}"
    assert request.url.params["extra_snippets"] == "true"
    assert request.url.params["full_content"] == "markdown"
    assert request.url.params["market"] == "de-de"


@pytest.mark.asyncio
async def test_leaves_the_market_to_staan_when_none_is_given(calls: RecordedCalls) -> None:
    await _client().search("vector database comparison")

    assert "market" not in calls.requests[0].url.params


@pytest.mark.asyncio
async def test_keeps_each_page_and_its_passages_and_drops_hits_without_a_link(calls: RecordedCalls) -> None:
    results = await _client().search("vector database comparison")

    assert [result.url for result in results] == [
        "https://a.example/vector-databases",
        "https://b.example",
        "https://c.example",
    ]
    assert results[0].content == "# Vector databases\n\nChoosing one matters."
    assert results[0].extra_snippets == ["Vector databases store embeddings."]
    assert results[1].content is None
    assert results[2].title == ""
    assert results[2].snippet == ""


@pytest.mark.asyncio
async def test_keeps_only_as_many_hits_as_asked_for(calls: RecordedCalls) -> None:
    results = await _client().search("vector database comparison", max_results=1)

    assert len(results) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["empty", "no web"])
async def test_an_answer_without_results_is_an_empty_search(calls: RecordedCalls, query: str) -> None:
    assert await _client().search(query) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "reason"),
    [("html", "unreadable answer (JSONDecodeError)"), ("list", "unreadable answer (AttributeError)")],
)
async def test_an_answer_of_another_shape_is_unavailable(calls: RecordedCalls, query: str, reason: str) -> None:
    client = _client()

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search(query)

    assert raised.value.reason == reason


@pytest.mark.asyncio
async def test_a_refusal_with_an_unreadable_body_names_the_status(calls: RecordedCalls) -> None:
    client = _client()

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search("broken refusal")

    assert raised.value.reason == "HTTP 502"


@pytest.mark.asyncio
async def test_goes_through_the_platform_proxy_when_one_is_set(calls: RecordedCalls) -> None:
    await _client(proxy_url="http://browser-proxy:3128").search("vector database comparison")

    assert calls.client_options[0]["proxy"] == "http://browser-proxy:3128"


@pytest.mark.asyncio
async def test_a_refused_key_is_named_without_the_key(calls: RecordedCalls) -> None:
    client = _client()

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search("refused")

    assert raised.value.reason == "HTTP 401 INVALID_CREDENTIALS"
    assert API_KEY not in str(raised.value)


@pytest.mark.asyncio
async def test_a_refusal_without_a_code_names_the_status(calls: RecordedCalls) -> None:
    client = _client()

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search("overloaded")

    assert raised.value.reason == "HTTP 503"


@pytest.mark.asyncio
@pytest.mark.parametrize(("query", "reason"), [("slow", "ReadTimeout"), ("corrupt", "DecodingError")])
async def test_an_unreachable_or_garbled_staan_is_unavailable(calls: RecordedCalls, query: str, reason: str) -> None:
    client = _client()

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search(query)

    assert raised.value.reason == f"unreachable ({reason})"


@pytest.mark.asyncio
async def test_the_time_limit_covers_the_whole_request(calls: RecordedCalls) -> None:
    """No single phase of this request times out in httpx, so only the outer limit can end it."""
    client = StaanClient(StaanSettings(API_KEY=SecretStr(API_KEY), BASE_URL="https://api.staan.test", TIMEOUT=0.05))

    with pytest.raises(StaanUnavailableError) as raised:
        await client.search("trickling")

    assert raised.value.reason == "no answer within 0.05 s"


@pytest.mark.parametrize(
    ("published_date", "published_on"),
    [
        ("2026-10-28T00:00:00Z", date(2026, 10, 28)),
        ("2026-10-28", date(2026, 10, 28)),
        (None, None),
        ("", None),
        ("last week", None),
        (1_761_609_600, None),
    ],
)
def test_a_publication_date_is_kept_only_when_it_reads_as_one(published_date: Any, published_on: date | None) -> None:
    hit = {"url": "https://a.example", "published_date": published_date}

    assert StaanResult.from_staan(hit).published_on == published_on


@pytest.mark.asyncio
@pytest.mark.parametrize("api_key", [None, ""])
async def test_without_a_key_nothing_is_sent(calls: RecordedCalls, api_key: str | None) -> None:
    client = _client(api_key=api_key)

    with pytest.raises(StaanUnavailableError):
        await client.search("vector database comparison")

    assert calls.requests == []


@pytest.mark.parametrize(("api_key", "configured"), [(None, False), ("", False), (API_KEY, True)])
def test_staan_is_configured_only_with_a_key(api_key: str | None, configured: bool) -> None:
    key = SecretStr(api_key) if api_key is not None else None

    assert StaanSettings(API_KEY=key).is_configured is configured


def test_the_key_never_shows_in_the_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STAAN_API_KEY", API_KEY)

    settings = StaanSettings()

    assert settings.is_configured
    assert API_KEY not in repr(settings)
    assert API_KEY not in str(settings.model_dump())


@pytest.mark.parametrize(
    ("language", "market"),
    [
        ("de", StaanMarket.DE_DE),
        ("de-CH", StaanMarket.DE_DE),
        ("EN", StaanMarket.EN_GB),
        ("fr", StaanMarket.FR_FR),
        ("it", StaanMarket.EN_GB),
    ],
)
def test_each_platform_language_maps_to_a_market(language: str, market: StaanMarket) -> None:
    assert StaanMarket.for_language(language) is market


@pytest.mark.parametrize("language", ["auto", "es", ""])
def test_any_other_language_has_no_market(language: str) -> None:
    assert StaanMarket.for_language(language) is None
