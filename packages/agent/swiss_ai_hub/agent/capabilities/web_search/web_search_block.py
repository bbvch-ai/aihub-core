from typing import Annotated, Self

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from llama_index.core.utils import get_tokenizer
from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import IngestedNode, combine_nodes_in_order
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.web_fetch.fetched_web_page import FetchedWebPage
from swiss_ai_hub.agent.capabilities.web_search.search_hit_text import SearchHitText
from swiss_ai_hub.agent.capabilities.web_search.web_search_config import PAGES_CHARACTER_BUDGET
from swiss_ai_hub.agent.capabilities.web_search.web_search_hit import WebSearchHit
from swiss_ai_hub.agent.capabilities.web_search.web_search_hits import WebSearchHits
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

# About one snippet. With less for each, the last hits are left out rather than listed with nothing to read.
MIN_HIT_TOKENS = 60


class WebSearchBlock(BaseModel):
    """What one search hands the model: its hits as retrieved knowledge is rendered, and how to use them."""

    nodes: Annotated[list[IngestedNode], Field(description="The hits the model reads, best first.")]
    messages: Annotated[list[ChatMessage], Field(description="The system messages that carry them.")]

    @property
    def text(self) -> str:
        return self.text_of(self.messages)

    @staticmethod
    def text_of(messages: list[ChatMessage]) -> str:
        """The block as the result of a tool call."""
        return "\n\n".join(message.content for message in messages if message.content)

    @classmethod
    def of(
        cls,
        found: WebSearchHits,
        pages: Annotated[dict[str, FetchedWebPage], "The pages read whole, by URL."],
        queries: list[str],
        cite_sources: bool,
        t: LocaleHandler,
        max_tokens: Annotated[int | None, "Where a tool loop cuts the result; none leaves the character budget."],
    ) -> Self:
        def render(texts: list[SearchHitText]) -> Self:
            nodes = [cls._node(hit, pages.get(hit.url), text) for hit, text in zip(found.hits, texts, strict=False)]
            return cls(nodes=nodes, messages=cls._messages(nodes, queries, found.unanswered, cite_sources, t))

        texts = [cls._text(hit, pages.get(hit.url), t) for hit in found.hits]
        texts = SearchHitText.sharing(texts, PAGES_CHARACTER_BUDGET, len)
        if max_tokens is None:
            return render(texts)

        room = max_tokens - cls._tokens(render([text.emptied() for text in texts]).text)
        while len(texts) > 1 and room < sum(min(cls._tokens(text.text), MIN_HIT_TOKENS) for text in texts):
            texts = texts[:-1]
            room = max_tokens - cls._tokens(render([text.emptied() for text in texts]).text)
        block = render(SearchHitText.sharing(texts, room, cls._tokens))
        while room > 0 and (excess := cls._tokens(block.text) - max_tokens) > 0:
            room -= excess
            block = render(SearchHitText.sharing(texts, room, cls._tokens))
        return block

    @staticmethod
    def _tokens(text: str) -> int:
        """Counted as the tool loop counts a result it may cut (`LLMConfig.token_counter`)."""
        return len(get_tokenizer()(text))

    @staticmethod
    def _text(hit: WebSearchHit, page: FetchedWebPage | None, t: LocaleHandler) -> SearchHitText:
        """A page read whole is its text. When that does not fit, the passages the provider found relevant come before
        the page's start, which is often a menu or an introduction."""
        passages = hit.joined_passages
        excerpt_marker = t("agent.web_search.prompt.excerpt_marker")
        if page is None:
            text = passages or hit.snippet
            marker = excerpt_marker if passages else t("agent.web_search.prompt.snippet_marker")
            return SearchHitText(text=text, best_first=text, marker=marker, cut_marker=marker)
        truncated_marker = t("agent.web_fetch.prompt.truncated_marker")
        return SearchHitText(
            text=page.markdown,
            best_first=WebSearchHit.join_passages([*hit.passages, page.markdown]),
            marker=truncated_marker if page.truncated else "",
            cut_marker=excerpt_marker if passages else truncated_marker,
        )

    @staticmethod
    def _node(hit: WebSearchHit, page: FetchedWebPage | None, text: SearchHitText) -> IngestedNode:
        content = f"{text.text}\n\n{text.marker}".strip()
        if page is None:
            return hit.to_ingested_node(content)
        return page.to_ingested_node().model_copy(
            update={
                "content": content,
                "document_title": page.title or hit.title or hit.url,
                "record_fields": hit.record_fields,
            }
        )

    @staticmethod
    def _messages(
        nodes: list[IngestedNode], queries: list[str], unanswered: list[str], cite_sources: bool, t: LocaleHandler
    ) -> list[ChatMessage]:
        """The hits and the rule for naming them, or a note that nothing was found. A query no provider answered is
        named as failed, since "nothing found" would be a claim about the web."""
        texts = []
        if nodes:
            source_rule = "lib.prompt.citations.instruction" if cite_sources else "agent.web_search.prompt.name_sources"
            texts.append(t(source_rule))
        elif searched := [query for query in queries if query not in unanswered]:
            texts.append(t("agent.web_search.prompt.no_results", queries=WebSearchBlock._listing(searched)))
        if unanswered:
            texts.append(t("agent.web_search.prompt.unanswered", queries=WebSearchBlock._listing(unanswered)))
        context = AgentLocaleString.from_i18n_path("agent.web_search.prompt.context")
        return [
            *([combine_nodes_in_order(nodes, t, context)] if nodes else []),
            *(ChatMessage(role=MessageRole.SYSTEM, content=text) for text in texts),
        ]

    @staticmethod
    def _listing(queries: list[str]) -> str:
        return "\n".join(f"- {query}" for query in queries)
