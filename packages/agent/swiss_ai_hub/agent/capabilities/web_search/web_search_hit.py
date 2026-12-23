import hashlib
from datetime import UTC, date, datetime
from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import WebSearchResult
from swiss_ai_hub.core.generative_ai import IngestedNode
from swiss_ai_hub.core.infrastructure import SearxngResult, StaanResult

from swiss_ai_hub.agent.capabilities.web_fetch.fetched_web_page import WEB_NAMESPACE, FetchedWebPage
from swiss_ai_hub.agent.capabilities.web_fetch.page_content_converter import MIN_CONTENT_CHARACTERS

STAAN_ENGINE = "staan"
PUBLISHED_AT = "published_at"
PASSAGE_SEPARATOR = "\n\n[…]\n\n"
ELLIPSIS = " […]"


class WebSearchHit(BaseModel):
    """A hit whose page was not read whole, convertible to a node so its excerpt is cited like a page read.

    The node's id comes from the URL alone, as a fetched page's does, so the same site has one citation id whether
    it was read or only found.
    """

    url: Annotated[str, Field(description="The page the hit links to.")]
    title: Annotated[str, Field(description="The page's title as the search engine reported it.")] = ""
    snippet: Annotated[str, Field(description="The search engine's excerpt of the page.")] = ""
    engine: Annotated[str, Field(description="The search engine that ranked the hit highest.")] = ""
    page: Annotated[
        str | None,
        Field(description="The page's text as markdown when the search provider read it, so the browser need not."),
    ] = None
    passages: Annotated[
        list[str],
        Field(description="The page's passages that match the query best, best first, when the provider sent any."),
    ] = []
    published_on: Annotated[date | None, Field(description="The day the page was published, when it is known.")] = None
    found_at: Annotated[datetime, Field(description="When the search returned the hit.")] = Field(
        default_factory=lambda: datetime.now(UTC)
    )

    @classmethod
    def from_searxng(cls, result: SearxngResult) -> Self:
        return cls(url=result.url, title=result.title, snippet=result.content, engine=result.engine)

    @classmethod
    def from_staan(cls, result: StaanResult) -> Self:
        return cls(
            url=result.url,
            title=result.title,
            snippet=result.snippet,
            engine=STAAN_ENGINE,
            page=result.content,
            passages=result.extra_snippets,
            published_on=result.published_on,
        )

    @property
    def has_page(self) -> bool:
        """Whether the provider read the page, judged as an empty page read by the browser is."""
        return self.page is not None and len("".join(self.page.split())) >= MIN_CONTENT_CHARACTERS

    @property
    def record_fields(self) -> dict[str, str]:
        """What the model reads beside the hit's title. Only a known publication date is named: the node's own dates
        say when the search ran, which must not pass for the page's age."""
        return {PUBLISHED_AT: self.published_on.isoformat()} if self.published_on else {}

    def excerpt(self, max_characters: int) -> str:
        """The best passages that fit whole, best first, or the start of the best one when none fits. Empty when there
        are none or the room left holds less than the snippet does, so the snippet stands in."""
        kept: list[str] = []
        room = max_characters
        for passage in self.passages:
            if len(passage) > room:
                continue
            kept.append(passage)
            room -= len(passage) + len(PASSAGE_SEPARATOR)
        return PASSAGE_SEPARATOR.join(kept) or self._start_of_the_best_passage(max_characters)

    def _start_of_the_best_passage(self, max_characters: int) -> str:
        room = max_characters - len(ELLIPSIS)
        if not self.passages or room <= len(self.snippet):
            return ""
        start = self.passages[0][: room + 1]
        return (start.rsplit(maxsplit=1)[0] if " " in start.strip() else start[:room]) + ELLIPSIS

    def to_fetched_page(self, max_characters: int) -> FetchedWebPage:
        """The page the provider read, cut to the characters each page of the search may keep."""
        return FetchedWebPage.within(self.url, self.title or None, self.page or "", max_characters)

    def to_result(self, read: bool) -> WebSearchResult:
        return WebSearchResult(url=self.url, title=self.title, snippet=self.snippet, engine=self.engine, read=read)

    def to_ingested_node(self, text: str, marker: str) -> IngestedNode:
        """`marker` says that `text` is an excerpt or a snippet, so the answer does not present it as the page."""
        hit_id = hashlib.sha256(self.url.encode("utf-8")).hexdigest()
        found_at = self.found_at.isoformat()
        return IngestedNode(
            id=hit_id,
            document_id=hit_id,
            source=self.url,
            source_origin=self.url,
            namespace=WEB_NAMESPACE,
            document_title=self.title or self.url,
            content=f"{text}\n\n{marker}".strip(),
            record_fields=self.record_fields,
            created_at=found_at,
            updated_at=found_at,
            inserted_at=found_at,
        )
