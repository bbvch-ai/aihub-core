from typing import ClassVar

from pydantic import ValidationError
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.events.agent import (
    ChatFeature,
    SearchWebEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolDefinition,
    ToolResultEvent,
    WebFetchFailure,
    WebSearchedEvent,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.capability import Capability
from swiss_ai_hub.agent.capabilities.requested_features import RequestedFeatures
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.capabilities.web_fetch.fetched_web_page import FetchedWebPage
from swiss_ai_hub.agent.capabilities.web_fetch.url_extractor import UrlExtractor
from swiss_ai_hub.agent.capabilities.web_fetch.web_page_fetcher import WebPageFetcher
from swiss_ai_hub.agent.capabilities.web_search.web_search_arguments import WebSearchArguments
from swiss_ai_hub.agent.capabilities.web_search.web_search_block import WebSearchBlock
from swiss_ai_hub.agent.capabilities.web_search.web_search_config import WebSearchConfig
from swiss_ai_hub.agent.capabilities.web_search.web_search_fields import WebSearchFields
from swiss_ai_hub.agent.capabilities.web_search.web_search_hit import WebSearchHit
from swiss_ai_hub.agent.capabilities.web_search.web_search_hits import WebSearchHits
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString
from swiss_ai_hub.agent.workflow.decorators.precondition import precondition
from swiss_ai_hub.agent.workflow.decorators.step import step

SEARCH_WEB_TOOL = "search_web"


@precondition()
async def searches_the_web(call: ToolCallApprovedEvent) -> bool:
    return call.name == SEARCH_WEB_TOOL


@precondition()
async def answers_a_search_call(searched: WebSearchedEvent, decided: ToolCallsDecidedEvent) -> bool:
    return searched.tool_call_id is not None and searched.tool_call_id in decided.tool_call_ids


class WebSearch(Capability):
    """
    Searching the web through Staan, or the platform's SearXNG when Staan is not set up or cannot answer, as one call
    and as a tool any agent can offer:

    - `search(queries)` is answered with `WebSearchedEvent`: the hits, and one context block with the best hits read
      whole and excerpts of the rest, empty while the profile has web search off or the user's Web Search toggle
      is. Pass the block to `Conversation.compose(...)`.
    - In a tool set, the model searches when it decides it needs to, offered only while the toggle is on.

    It serves the Web Search chat toggle, but only on profiles that turned it on: elsewhere no toggle shows. Hits are
    read through the platform's browser like a linked page, and come back cited like retrieved knowledge.
    """

    calls: ClassVar[dict] = {SearchWebEvent: (WebSearchedEvent,)}
    required_config: ClassVar[type[WebSearchFields]] = WebSearchFields
    chat_feature: ClassVar[ChatFeature] = ChatFeature.WEB_SEARCH
    chat_feature_config_field: ClassVar[str] = "web_search"

    SearchRequest = SearchWebEvent
    Searched = WebSearchedEvent

    tool_name: ClassVar[str] = SEARCH_WEB_TOOL
    tool_options: ClassVar[ToolOptions] = ToolOptions(
        label=AgentLocaleString.from_i18n_path("agent.web_search.tool.label"),
        approval_summary=AgentLocaleString.from_i18n_path("agent.web_search.tool.approval_summary"),
    )

    @classmethod
    def tool_definition(cls, context: ToolContext) -> ToolDefinition | None:
        """Offered while the profile searches the web; the tool loop withholds it while the toggle is off."""
        config = context.agent_config
        if not isinstance(config, WebSearchFields) or config.web_search is None:
            return None
        t = context.t
        return ToolDefinition(
            name=SEARCH_WEB_TOOL,
            description=t(
                "agent.web_search.tool.description",
                max_results=config.web_search.max_results,
                read_top_results=config.web_search.read_top_results,
            ),
            parameters=WebSearchArguments.schema_for(t),
        )

    @staticmethod
    def search(queries: list[str], web: WebSearchFields, cite_sources: bool = True) -> SearchWebEvent:
        """The request says whether the profile searches, so a chat client shows search progress only when it may
        happen. The user's toggle is checked by the step, so a blueprint calling this checks it too
        (`RequestedFeatures.contains`) before it asks; the step answers either way."""
        return SearchWebEvent(queries=list(queries), searching=web.web_search is not None, cite_sources=cite_sources)

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.web_search.steps.search_web.name"),
        description=AgentLocaleString.from_i18n_path("agent.web_search.steps.search_web.description"),
        icon="mdi:search-web",
    )
    async def web_search_step(
        agent: Agent,
        request: SearchWebEvent,
        web: WebSearchFields,
        agent_config: AgentConfig,
        run_context: RunContext,
        t: LocaleHandler,
    ) -> WebSearchedEvent:
        """Search, read the best hits whole and keep excerpts of the rest, as one block.

        Nothing is searched unless the profile searches the web and the user switched on Web Search for this message:
        a search sends words from the conversation outside the platform. Failing to reach SearXNG or the browser
        raises: that is a platform fault, not an empty search.
        """
        config = web.web_search
        queries = [query.strip() for query in request.queries if query.strip()]
        toggled_on = await RequestedFeatures.contains(ChatFeature.WEB_SEARCH, run_context, type(agent))
        if config is None or not queries or not toggled_on:
            return WebSearchedEvent(tool_call_id=request.tool_call_id)
        found = await WebSearchHits.search(queries, config, t.locale)
        hits = found.hits
        read = await WebSearch._read_best(hits[: config.read_top_results], config)
        pages = {page.url: page for page in read if isinstance(page, FetchedWebPage)}
        failures = [failure for failure in read if isinstance(failure, WebFetchFailure)]
        max_tokens = WebSearch._result_tokens(request, agent_config)
        block = WebSearchBlock.of(found, pages, queries, request.cite_sources, t, max_tokens)
        return WebSearchedEvent(
            queries=queries,
            results=[hit.to_result(read=hit.url in pages) for hit in hits],
            block=block.messages,
            grounding_nodes=block.nodes,
            failures=failures,
            unresponsive_engines=found.unresponsive_engines,
            notice=t("agent.web_search.notice.fallback") if found.fell_back else None,
            tool_call_id=request.tool_call_id,
        )

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.web_search.steps.search_as_tool.name"),
        description=AgentLocaleString.from_i18n_path("agent.web_search.steps.search_as_tool.description"),
        icon="mdi:search-web",
        precondition=searches_the_web,
    )
    async def web_search_tool_call_step(agent: Agent, call: ToolCallApprovedEvent) -> SearchWebEvent | ToolResultEvent:
        """The model chose to search: the same search as an explicit call, for the queries it wrote."""
        try:
            arguments = WebSearchArguments.model_validate(call.arguments)
        except ValidationError as error:
            return ToolResultEvent(
                tool_call_id=call.tool_call_id, name=call.name, content=f"Invalid arguments: {error}", is_error=True
            )
        return SearchWebEvent(queries=arguments.queries, cite_sources=call.cite_sources, tool_call_id=call.tool_call_id)

    @staticmethod
    @step(
        name=AgentLocaleString.from_i18n_path("agent.web_search.steps.answer_tool_call.name"),
        description=AgentLocaleString.from_i18n_path("agent.web_search.steps.answer_tool_call.description"),
        icon="mdi:search-web",
        precondition=answers_a_search_call,
    )
    async def web_search_tool_result_step(
        agent: Agent, searched: WebSearchedEvent, decided: ToolCallsDecidedEvent
    ) -> ToolResultEvent:
        """Hand the hits back to the loop: their text for the model, their block for a gathered answer."""
        return ToolResultEvent(
            tool_call_id=searched.tool_call_id,
            name=SEARCH_WEB_TOOL,
            content=WebSearchBlock.text_of(searched.block),
            block=searched.block,
        )

    @staticmethod
    async def _read_best(best: list[WebSearchHit], config: WebSearchConfig) -> list[FetchedWebPage | WebFetchFailure]:
        """The best hits whole: as the provider read them where it did, through the browser otherwise. Pages a site
        refuses the browser reach the answer this way, and every page read shares the search's character budget."""
        provided = [hit for hit in best if hit.has_page]
        to_fetch = UrlExtractor.classify([hit.url for hit in best if not hit.has_page]).urls
        characters = config.page_characters(len(provided) + len(to_fetch))
        fetched = await WebPageFetcher.fetch_all(to_fetch, config.timeout_seconds, characters)
        return [*(hit.to_fetched_page(characters) for hit in provided), *fetched]

    @staticmethod
    def _result_tokens(request: SearchWebEvent, agent_config: AgentConfig) -> int | None:
        """Where the tool loop will cut the answer to its call, so the hits are fitted to it instead of the last ones
        being cut off; an explicit call's block is not cut."""
        if request.tool_call_id is None or not isinstance(agent_config, ToolLoopFields):
            return None
        return agent_config.tool_loop.max_result_tokens
