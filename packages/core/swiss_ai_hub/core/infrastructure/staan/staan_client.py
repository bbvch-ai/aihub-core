import asyncio
from typing import Annotated

import httpx

from swiss_ai_hub.core.infrastructure.staan.staan_market import StaanMarket
from swiss_ai_hub.core.infrastructure.staan.staan_result import StaanResult
from swiss_ai_hub.core.infrastructure.staan.staan_settings import StaanSettings
from swiss_ai_hub.core.infrastructure.staan.staan_unavailable_error import StaanUnavailableError

SEARCH_PATH = "/v2/search/web"


class StaanClient:
    """Searches the web through Staan's "Web Search for AI" mode, which returns each hit's page as markdown, so pages
    that block the platform's browser still reach the answer.

    Every way Staan can fail to answer raises `StaanUnavailableError`, so a caller can fall back to another search.
    """

    def __init__(self, settings: StaanSettings | None = None) -> None:
        self._settings = settings or StaanSettings()

    async def search(
        self,
        query: Annotated[str, "What to search for."],
        market: Annotated[StaanMarket | None, "The market to rank results for; none leaves it to Staan."] = None,
        max_results: Annotated[int, "How many hits to keep, best first; Staan returns ten at most."] = 10,
    ) -> list[StaanResult]:
        params = {"q": query, "extra_snippets": "true", "full_content": "markdown"}
        if market:
            params["market"] = market
        response = await self._get(params)
        if response.is_error:
            raise StaanUnavailableError(self._refusal(response))
        return self._results(response)[:max_results]

    async def _get(self, params: dict[str, str]) -> httpx.Response:
        """httpx applies its timeout to each phase of a request, so a slowly arriving answer could outlast it many
        times over; the outer limit covers the request as a whole."""
        api_key = self._settings.API_KEY
        if api_key is None or not self._settings.is_configured:
            raise StaanUnavailableError("no API key configured")
        try:
            async with (
                asyncio.timeout(self._settings.TIMEOUT),
                httpx.AsyncClient(
                    base_url=self._settings.BASE_URL,
                    timeout=self._settings.TIMEOUT,
                    proxy=self._settings.PROXY_URL,
                    headers={"Authorization": f"Bearer {api_key.get_secret_value()}"},
                ) as http,
            ):
                return await http.get(SEARCH_PATH, params=params)
        except TimeoutError as error:
            raise StaanUnavailableError(f"no answer within {self._settings.TIMEOUT:g} s") from error
        except httpx.RequestError as error:
            raise StaanUnavailableError(f"unreachable ({type(error).__name__})") from error

    @staticmethod
    def _results(response: httpx.Response) -> list[StaanResult]:
        """An answer of another shape, such as a proxy's HTML page, counts as Staan not answering, so the caller still
        falls back instead of losing the search."""
        try:
            hits = (response.json().get("web") or {}).get("results") or []
            return [StaanResult.from_staan(hit) for hit in hits if StaanClient._opens(hit.get("url"))]
        except (ValueError, TypeError, AttributeError) as error:
            raise StaanUnavailableError(f"unreadable answer ({type(error).__name__})") from error

    @staticmethod
    def _opens(url: str | None) -> bool:
        """The address becomes a link in the chat, so only a web page's counts, as for SearXNG's hits."""
        return (url or "").lower().startswith(("https://", "http://"))

    @staticmethod
    def _refusal(response: httpx.Response) -> str:
        """Staan names its refusals (`INVALID_CREDENTIALS`), which tells a spent credit from a wrong key; a refusal
        that is not Staan's own JSON is named by its status alone."""
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            code = None
        return f"HTTP {response.status_code}" + (f" {code}" if code else "")
