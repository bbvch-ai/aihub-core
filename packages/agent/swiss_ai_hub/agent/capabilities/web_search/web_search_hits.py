import asyncio
import itertools
import logging
from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.infrastructure import (
    SearxngClient,
    SearxngLanguage,
    StaanClient,
    StaanMarket,
    StaanSettings,
    StaanUnavailableError,
)

from swiss_ai_hub.agent.capabilities.web_search.web_search_config import WebSearchConfig
from swiss_ai_hub.agent.capabilities.web_search.web_search_hit import WebSearchHit

logger = logging.getLogger(__name__)

STAAN_ENGINE = "staan"


class WebSearchHits(BaseModel):
    """The hits of one search, and what its providers did not answer.

    A deployment with a Staan key searches there first, since sites that refuse the platform's own search engines
    answer Staan. When Staan cannot answer, the same search runs on SearXNG, so a spent credit or an outage costs
    quality, never the answer.
    """

    hits: Annotated[list[WebSearchHit], Field(description="Every query's hits, best first, each site once.")] = []
    unresponsive_engines: Annotated[
        list[str], Field(description="The providers and engines that did not answer, each with its reason.")
    ] = []
    fell_back: Annotated[
        bool, Field(description="Staan was meant to answer but could not, so SearXNG answered instead.")
    ] = False

    @classmethod
    async def search(
        cls,
        queries: list[str],
        config: WebSearchConfig,
        locale: Annotated[str, "The user's language, which ranks Staan's results when the profile asks for any."],
    ) -> Self:
        staan = StaanSettings()
        if not staan.is_configured:
            return await cls._from_searxng(queries, config)
        try:
            return await cls._from_staan(queries, config, staan, cls._market(config, locale))
        except StaanUnavailableError as error:
            logger.warning("Web search falls back to SearXNG: %s", error)
            found = await cls._from_searxng(queries, config)
            unresponsive = [f"{STAAN_ENGINE}: {error.reason}", *found.unresponsive_engines]
            return found.model_copy(update={"unresponsive_engines": unresponsive, "fell_back": True})

    @staticmethod
    def _market(config: WebSearchConfig, locale: str) -> StaanMarket | None:
        """Staan ranks for `fr-fr` when it is told no market, so `auto` means the user's language rather than none;
        Italian has no market of its own and uses `en-gb` (`StaanMarket.for_language`)."""
        language = locale if config.language == SearxngLanguage.AUTO else config.language
        return StaanMarket.for_language(language)

    @classmethod
    async def _from_staan(
        cls, queries: list[str], config: WebSearchConfig, settings: StaanSettings, market: StaanMarket | None
    ) -> Self:
        client = StaanClient(settings)
        answers = await asyncio.gather(
            *(client.search(query, market=market, max_results=config.max_results) for query in queries)
        )
        rankings = [[WebSearchHit.from_staan(result) for result in answer] for answer in answers]
        return cls(hits=cls._interleaved(rankings, config.max_results))

    @classmethod
    async def _from_searxng(cls, queries: list[str], config: WebSearchConfig) -> Self:
        client = SearxngClient()
        answers = await asyncio.gather(
            *(
                client.search(
                    query,
                    engines=config.engines,
                    language=config.language,
                    safe_search=config.safe_search,
                    time_range=config.time_range,
                    max_results=config.max_results,
                )
                for query in queries
            )
        )
        rankings = [[WebSearchHit.from_searxng(result) for result in answer.results] for answer in answers]
        unresponsive = list(dict.fromkeys(engine for answer in answers for engine in answer.unresponsive_engines))
        return cls(hits=cls._interleaved(rankings, config.max_results), unresponsive_engines=unresponsive)

    @staticmethod
    def _interleaved(rankings: list[list[WebSearchHit]], max_results: int) -> list[WebSearchHit]:
        """Taken in turns so each query is represented, each site once, the best first; so a search with several
        queries is not filled by the first query's hits."""
        unique: dict[str, WebSearchHit] = {}
        for rank in itertools.zip_longest(*rankings):
            for hit in rank:
                if hit is not None:
                    unique.setdefault(hit.url, hit)
        return list(unique.values())[:max_results]
