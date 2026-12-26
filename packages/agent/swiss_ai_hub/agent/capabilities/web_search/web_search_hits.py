import asyncio
import itertools
import logging
from typing import Annotated, Self

import httpx
from pydantic import BaseModel, Field
from swiss_ai_hub.core.infrastructure import (
    SearxngAnswer,
    SearxngClient,
    SearxngLanguage,
    StaanClient,
    StaanMarket,
    StaanSettings,
    StaanUnavailableError,
)

from swiss_ai_hub.agent.capabilities.web_search.web_search_config import WebSearchConfig
from swiss_ai_hub.agent.capabilities.web_search.web_search_hit import STAAN_ENGINE, WebSearchHit

logger = logging.getLogger(__name__)

SEARXNG = "searxng"
# Longer addresses are left out: the model reads each hit's address, and one could take the room of the other hits.
MAX_URL_CHARACTERS = 1_000


class WebSearchHits(BaseModel):
    """The hits of one search, and what its providers did not answer.

    A deployment with a Staan key searches there first, since sites that refuse the platform's own search engines
    answer Staan. A query Staan cannot answer runs on SearXNG instead, so a spent credit or an outage costs quality,
    never the answer. Each query's ranking comes from one provider; the queries are only taken in turns, so the two
    providers' rankings are never weighed against each other.
    """

    hits: Annotated[list[WebSearchHit], Field(description="Every query's hits, best first, each site once.")] = []
    unresponsive_engines: Annotated[
        list[str], Field(description="The providers and engines that did not answer, each with its reason.")
    ] = []
    unanswered: Annotated[
        list[str], Field(description="The queries no provider answered, which is not the same as finding nothing.")
    ] = []
    fell_back: Annotated[
        bool, Field(description="Staan was meant to answer but answered no query, so SearXNG answered instead.")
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
            rankings, unresponsive, failed = await cls._searxng_rankings(queries, config)
            return cls(
                hits=cls._interleaved(rankings, config.max_results),
                unresponsive_engines=unresponsive,
                unanswered=failed,
            )
        client, market = StaanClient(staan), cls._market(config, locale)
        answers = await asyncio.gather(*(cls._staan_ranking(client, query, market, config) for query in queries))
        return await cls._with_backup(queries, answers, config)

    @classmethod
    async def _with_backup(
        cls,
        queries: list[str],
        answers: Annotated[list[list[WebSearchHit] | StaanUnavailableError], "Staan's answer to each query, in order."],
        config: WebSearchConfig,
    ) -> Self:
        """Only the queries Staan could not answer run again, on SearXNG; what Staan answered was paid for and stays."""
        refusals = [answer for answer in answers if isinstance(answer, StaanUnavailableError)]
        if not refusals:
            return cls(hits=cls._interleaved(answers, config.max_results))
        unanswered = [
            query for query, answer in zip(queries, answers, strict=True) if isinstance(answer, StaanUnavailableError)
        ]
        reasons = list(dict.fromkeys(f"{STAAN_ENGINE}: {refusal.reason}" for refusal in refusals))
        logger.warning(
            "Web search falls back to SearXNG for %d of %d queries: %s", len(refusals), len(queries), "; ".join(reasons)
        )
        fell_back = len(refusals) == len(queries)
        try:
            backup, unresponsive, failed = await cls._searxng_rankings(unanswered, config)
        except (httpx.HTTPError, ValueError) as error:
            if fell_back:
                raise
            logger.warning("SearXNG could not answer either, keeping Staan's answers: %s", type(error).__name__)
            backup, unresponsive, failed = [[] for _ in unanswered], [cls._failure(error)], unanswered
        remaining = iter(backup)
        rankings = [next(remaining) if isinstance(answer, StaanUnavailableError) else answer for answer in answers]
        return cls(
            hits=cls._interleaved(rankings, config.max_results),
            unresponsive_engines=[*reasons, *unresponsive],
            unanswered=failed,
            fell_back=fell_back and len(failed) < len(queries),
        )

    @staticmethod
    def _market(config: WebSearchConfig, locale: str) -> StaanMarket | None:
        """Staan ranks for `fr-fr` when it is told no market, so `auto` means the user's language rather than none;
        Italian has no market of its own and uses `en-gb` (`StaanMarket.for_language`)."""
        language = locale if config.language == SearxngLanguage.AUTO else config.language
        return StaanMarket.for_language(language)

    @staticmethod
    async def _staan_ranking(
        client: StaanClient, query: str, market: StaanMarket | None, config: WebSearchConfig
    ) -> list[WebSearchHit] | StaanUnavailableError:
        """The refusal is returned, not raised, so one failed query does not cancel the others."""
        try:
            results = await client.search(query, market=market, max_results=config.max_results)
        except StaanUnavailableError as error:
            return error
        return [WebSearchHit.from_staan(result) for result in results]

    @classmethod
    async def _searxng_rankings(
        cls, queries: list[str], config: WebSearchConfig
    ) -> tuple[list[list[WebSearchHit]], list[str], list[str]]:
        """Each query's hits, the engines that did not answer, and the queries no engine answered. It fails as a whole
        only when SearXNG itself could not be asked for any of them."""
        client = SearxngClient()
        answers = await asyncio.gather(*(cls._searxng_answer(client, query, config) for query in queries))
        failures = [answer for answer in answers if isinstance(answer, Exception)]
        if failures and len(failures) == len(queries):
            raise failures[0]
        answered = [SearxngAnswer() if isinstance(answer, Exception) else answer for answer in answers]
        unresponsive = [
            *(engine for answer in answered for engine in answer.unresponsive_engines),
            *(cls._failure(failure) for failure in failures),
        ]
        failed = [query for query, answer in zip(queries, answers, strict=True) if cls._is_unanswered(answer)]
        rankings = [[WebSearchHit.from_searxng(result) for result in answer.results] for answer in answered]
        return rankings, list(dict.fromkeys(unresponsive)), failed

    @staticmethod
    async def _searxng_answer(
        client: SearxngClient, query: str, config: WebSearchConfig
    ) -> SearxngAnswer | httpx.HTTPError | ValueError:
        """The failure is returned, not raised, so one failed query does not cost the others their answers."""
        try:
            return await client.search(
                query,
                engines=config.engines,
                language=config.language,
                safe_search=config.safe_search,
                time_range=config.time_range,
                max_results=config.max_results,
            )
        except (httpx.HTTPError, ValueError) as error:
            return error

    @staticmethod
    def _is_unanswered(answer: SearxngAnswer | httpx.HTTPError | ValueError) -> bool:
        """SearXNG answers with no hits, not an error, when its engines refuse (a CAPTCHA, a rate limit); the refusing
        engines are what tells that apart from a search that matched nothing."""
        return isinstance(answer, Exception) or (not answer.results and bool(answer.unresponsive_engines))

    @staticmethod
    def _failure(error: Exception) -> str:
        return f"{SEARXNG}: {type(error).__name__}"

    @staticmethod
    def _interleaved(rankings: list[list[WebSearchHit]], max_results: int) -> list[WebSearchHit]:
        """Taken in turns so each query is represented, each site once, the best first; so a search with several
        queries is not filled by the first query's hits."""
        unique: dict[str, WebSearchHit] = {}
        for rank in itertools.zip_longest(*rankings):
            for hit in rank:
                if hit is not None and len(hit.url) <= MAX_URL_CHARACTERS:
                    unique.setdefault(hit.url, hit)
        return list(unique.values())[:max_results]
