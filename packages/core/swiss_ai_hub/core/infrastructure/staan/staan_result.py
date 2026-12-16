from typing import Annotated, Any, Self

from pydantic import BaseModel, Field


class StaanResult(BaseModel):
    """One hit from Staan's web search, with the page itself when Staan has it, so the agent need not open it."""

    url: Annotated[str, Field(description="The page the hit links to.")]
    title: Annotated[str, Field(description="The page's title as Staan reported it.")] = ""
    snippet: Annotated[str, Field(description="Staan's short excerpt of the page.")] = ""
    extra_snippets: Annotated[
        list[str], Field(description="The passages of the page Staan found most relevant to the query, best first.")
    ] = []
    content: Annotated[
        str | None, Field(description="The page's text as markdown, or None when Staan could not provide it.")
    ] = None

    @classmethod
    def from_staan(cls, hit: dict[str, Any]) -> Self:
        full_content = hit.get("full_content") or {}
        return cls(
            url=hit["url"],
            title=hit.get("title") or "",
            snippet=hit.get("snippet") or "",
            extra_snippets=[passage["chunk"] for passage in hit.get("extra_snippets") or [] if passage.get("chunk")],
            content=full_content.get("text") or None,
        )
