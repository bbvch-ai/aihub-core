"""The document tools list, search and read whole knowledge documents, only when the profile switches them on, and
never outside the collections of the run and the profile's glob, whatever the model asks for."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import KnowledgeDocumentReadEvent
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    CitationId,
    KnowledgeContentLine,
    KnowledgeContentMatch,
    KnowledgeContentSearchResult,
    KnowledgeContentSearchTimeoutError,
    KnowledgeDocument,
    KnowledgeDocumentListing,
    KnowledgeDocumentNotFoundError,
    KnowledgeDocumentPendingError,
    KnowledgeDocumentSummary,
    KnowledgeSemanticMatch,
    KnowledgeSemanticPassage,
    KnowledgeSemanticRanking,
    KnowledgeSemanticSearchUnavailableError,
)
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_fields import KnowledgeDocumentFields
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools import (
    LISTING_PAGE_SIZE,
    RANK_KNOWLEDGE_DOCUMENTS_TOOL,
    RANKING_PAGE_SIZE,
    READ_CHARACTERS,
    KnowledgeDocumentTools,
)
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

TOOLS = "swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools"
SCOPE = f"{TOOLS}.KnowledgeDocumentScope.for_tool"
FINANCE = BucketNamespacePair(bucket_name="finance-db", namespace_name="invoices")


class DocumentToolsConfig(KnowledgeDocumentFields, AgentConfig):
    pass


def _config(enabled: bool = True) -> DocumentToolsConfig:
    return DocumentToolsConfig(
        agent_id="documents",
        name=LocaleString(en="Documents"),
        description=LocaleString(en="Documents fixture"),
        knowledge_documents=KnowledgeDocumentConfig(enabled=enabled),
    )


def _tools(config: AgentConfig | None = None, user_text: str = "") -> KnowledgeDocumentTools:
    context = ToolContext(
        agent_config=config or _config(),
        displayer=MagicMock(spec=EventDisplayer),
        t=AgentLocaleHandler("en"),
        user_text=user_text,
    )
    return KnowledgeDocumentTools(context)


def _scope(restricting_glob: str | None = "invoices/**") -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="Finance")],
        restricting_glob=restricting_glob,
    )


def _summary(path: str, document_id: str | None = None) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=document_id or path.replace("/", "-"),
        collection=FINANCE,
        collection_name=f"{FINANCE.bucket_name}/{FINANCE.namespace_name}",
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
    )


def _listing(*paths: str) -> KnowledgeDocumentListing:
    return KnowledgeDocumentListing.from_summaries([_summary(path) for path in paths])


def test_disabled_tools_are_not_offered():
    assert _tools(_config(enabled=False)).to_tool_list() == []


def test_a_config_without_the_document_settings_offers_no_tools():
    config = AgentConfig(agent_id="plain", name=LocaleString(en="Plain"), description=LocaleString(en="Plain"))

    assert _tools(config).to_tool_list() == []


def test_enabled_tools_are_all_offered():
    names = {tool.metadata.name for tool in _tools().to_tool_list()}

    assert names == {
        "list_knowledge_documents",
        "search_knowledge_content",
        "read_knowledge_document",
        RANK_KNOWLEDGE_DOCUMENTS_TOOL,
    }


@pytest.mark.asyncio
async def test_a_listing_never_leaves_the_profiles_glob_whatever_the_model_asks_for():
    listing = _listing("invoices/2025/acme.pdf", "contracts/acme.pdf", "invoices/2024/globex.pdf")
    with (
        patch(SCOPE, AsyncMock(return_value=_scope())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        text = await _tools().list_knowledge_documents(path_glob="**", path_regex="acme")

    assert "invoices/2025/acme.pdf" in text
    assert "contracts/" not in text
    assert text.startswith("Documents 1-1 of 1.")


@pytest.mark.asyncio
async def test_a_long_listing_comes_in_pages_that_say_where_to_continue():
    listing = _listing(*(f"invoices/2025/inv-{index:03d}.pdf" for index in range(LISTING_PAGE_SIZE + 5)))
    with (
        patch(SCOPE, AsyncMock(return_value=_scope())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        first = await _tools().list_knowledge_documents(path_glob="**")
        second = await _tools().list_knowledge_documents(path_glob="**", offset=LISTING_PAGE_SIZE)

    assert first.startswith(f"Documents 1-{LISTING_PAGE_SIZE} of {LISTING_PAGE_SIZE + 5}; more with offset=60.")
    assert second.startswith(f"Documents 61-{LISTING_PAGE_SIZE + 5} of {LISTING_PAGE_SIZE + 5}.")
    assert len(first) / 4 < 3000


async def _list_with(listing: KnowledgeDocumentListing, user_text: str = "", **arguments: object) -> str:
    with (
        patch(SCOPE, AsyncMock(return_value=_scope())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        return await _tools(user_text=user_text).list_knowledge_documents(**arguments)


@pytest.mark.asyncio
async def test_a_listing_with_a_period_leaves_out_documents_dated_outside_it_and_says_how_many():
    listing = _listing("invoices/2024/a.pdf", "invoices/2025/b.pdf", "invoices/c.pdf", "invoices/2026-01/d.pdf")

    text = await _list_with(listing, path_glob="**", period_start="2025-01-01", period_end="2025-12-31")

    assert text.startswith("Documents 1-2 of 2.")
    assert (
        "The period left out 2 documents dated outside it by their path; of the documents listed, 1 have no date in "
        "their path and are kept."
    ) in text
    assert "invoices/2025/b.pdf" in text
    assert "invoices/c.pdf" in text
    assert "invoices/2024/a.pdf" not in text


@pytest.mark.asyncio
async def test_a_period_that_leaves_out_every_matching_document_says_so():
    text = await _list_with(_listing("invoices/2024/a.pdf", "invoices/2023/b.pdf"), path_glob="**", period_start="2025")

    assert text.startswith(
        "No document path matches within the period: 2 matching documents are dated outside it by their path."
    )
    assert "'invoices/2023/b.pdf', 'invoices/2024/a.pdf'" in text


@pytest.mark.asyncio
async def test_an_unreadable_period_fails_the_call():
    listing = _listing("invoices/2024/a.pdf")

    with pytest.raises(ValueError, match="names no date"):
        await _list_with(listing, path_glob="**", period_start="last year")


YEAR_2025 = {"period_start": "2025-01-01", "period_end": "2025-12-31"}
YEAR_FOLDERS = ("invoices/2024/a.pdf", "invoices/2025/b.pdf", "invoices/undated.pdf")


@pytest.mark.parametrize("regex", [None, ""])
@pytest.mark.asyncio
async def test_a_year_folder_that_repeats_the_period_is_widened_and_the_searched_glob_named(regex: str | None):
    text = await _list_with(
        _listing(*YEAR_FOLDERS),
        user_text="list the invoices of 2025",
        path_glob="invoices/2025/**",
        path_regex=regex,
        **YEAR_2025,
    )

    assert text.startswith("Documents 1-2 of 2.")
    assert "Searched 'invoices/**', since the date folder only repeats the period." in text.splitlines()[0]
    assert "invoices/undated.pdf" in text
    assert "invoices/2024/a.pdf" not in text


@pytest.mark.asyncio
async def test_a_widened_glob_that_still_lists_nothing_names_the_glob_searched():
    text = await _list_with(_listing("invoices/2024/a.pdf"), path_glob="invoices/2025/**", **YEAR_2025)

    assert text.startswith("No document path matches within the period: 1 matching documents")
    assert text.endswith("Searched 'invoices/**', since the date folder only repeats the period.")


@pytest.mark.asyncio
async def test_a_year_folder_the_user_wrote_as_a_path_is_listed_as_written():
    text = await _list_with(
        _listing(*YEAR_FOLDERS),
        user_text="list the files in invoices/2025",
        path_glob="invoices/2025/**",
        **YEAR_2025,
    )

    assert text.startswith("Documents 1-1 of 1.")
    assert "Searched" not in text


@pytest.mark.asyncio
async def test_without_a_period_a_year_folder_is_listed_as_before():
    text = await _list_with(
        _listing(*YEAR_FOLDERS), user_text="list the invoices of 2025", path_glob="invoices/2025/**"
    )

    assert text == (
        f"Documents 1-1 of 1. {_scope().describe()}\nid | collection | path | pages\n"
        "invoices-2025-b.pdf | finance/invoices | invoices/2025/b.pdf | -"
    )


def test_the_listing_tool_offers_no_year_glob():
    tool = next(tool for tool in _tools().to_tool_list() if tool.metadata.name == "list_knowledge_documents")
    parameters = tool.metadata.get_parameters_dict()["properties"]

    assert "2025" not in parameters["path_glob"]["description"]
    assert "by name, folder or file type" in tool.metadata.description
    assert "folder, year" not in tool.metadata.description
    assert {"period_start", "period_end"} <= set(parameters)


@pytest.mark.asyncio
async def test_an_empty_listing_shows_what_paths_look_like():
    with (
        patch(SCOPE, AsyncMock(return_value=_scope())),
        patch(
            f"{TOOLS}.KnowledgeDocumentReader.list_documents",
            AsyncMock(return_value=_listing("invoices/2025/acme-0001.pdf", "contracts/secret.pdf")),
        ),
    ):
        text = await _tools().list_knowledge_documents(path_glob="Acme*2025")

    assert text.startswith("No document path matches.")
    assert "'invoices/2025/acme-0001.pdf'" in text
    assert "contracts/secret.pdf" not in text


@pytest.mark.asyncio
async def test_a_content_search_applies_the_profiles_glob_next_to_the_models():
    match = KnowledgeContentMatch(
        summary=_summary("invoices/2025/acme.pdf"),
        lines=[KnowledgeContentLine(line_number=3, start=40, end=60, text="Server rack 1200 CHF", clipped=False)],
        matching_line_count=1,
    )
    search = AsyncMock(return_value=KnowledgeContentSearchResult(matches=[match], total_documents=1, next_offset=None))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeContentSearch.search", search):
        text = await _tools().search_knowledge_content(query="rack", path_glob="**/*.pdf")

    assert search.await_args.kwargs["path_globs"] == ["invoices/**", "**/*.pdf"]
    assert "line 3 at 40: Server rack 1200 CHF" in text


@pytest.mark.asyncio
async def test_a_document_with_more_matching_lines_than_shown_warns_against_adding_up_the_shown_ones():
    match = KnowledgeContentMatch(
        summary=_summary("invoices/billing.xlsx"),
        lines=[
            KnowledgeContentLine(line_number=86, start=11499, end=11600, text="Toner 100 ml | 25", clipped=False),
            KnowledgeContentLine(line_number=87, start=11631, end=11730, text="Toner 240 ml | 14", clipped=False),
        ],
        matching_line_count=72,
    )
    search = AsyncMock(return_value=KnowledgeContentSearchResult(matches=[match], total_documents=1, next_offset=None))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeContentSearch.search", search):
        text = await _tools().search_knowledge_content(query="toner")

    assert "(72 matching lines, the first 2 shown)" in text
    assert text.splitlines()[-1].startswith("Not every matching line is shown")


@pytest.mark.asyncio
async def test_a_page_with_one_cut_document_marks_only_that_one_and_warns_once():
    cut = KnowledgeContentMatch(
        summary=_summary("invoices/billing.xlsx", "a" * 24),
        lines=[
            KnowledgeContentLine(line_number=86, start=11499, end=11600, text="Toner 100 ml | 25", clipped=False),
            KnowledgeContentLine(line_number=87, start=11631, end=11730, text="Toner 240 ml | 14", clipped=False),
        ],
        matching_line_count=72,
    )
    whole = KnowledgeContentMatch(
        summary=_summary("invoices/2025/acme.pdf", "b" * 24),
        lines=[KnowledgeContentLine(line_number=3, start=40, end=60, text="Toner 50 ml | 2", clipped=False)],
        matching_line_count=1,
    )
    search = AsyncMock(
        return_value=KnowledgeContentSearchResult(matches=[cut, whole], total_documents=2, next_offset=None)
    )
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeContentSearch.search", search):
        text = await _tools().search_knowledge_content(query="toner")

    assert text.count("matching lines, the first") == 1
    assert "(72 matching lines, the first 2 shown)" in text
    assert text.count("Not every matching line is shown") == 1


@pytest.mark.asyncio
async def test_a_search_showing_every_matching_line_adds_no_warning():
    match = KnowledgeContentMatch(
        summary=_summary("invoices/2025/acme.pdf"),
        lines=[KnowledgeContentLine(line_number=3, start=40, end=60, text="Server rack 1200 CHF", clipped=False)],
        matching_line_count=1,
    )
    search = AsyncMock(return_value=KnowledgeContentSearchResult(matches=[match], total_documents=1, next_offset=None))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeContentSearch.search", search):
        text = await _tools().search_knowledge_content(query="rack")

    assert "matching lines" not in text
    assert "Not every matching line is shown" not in text


@pytest.mark.asyncio
async def test_a_search_without_matches_suggests_other_queries():
    search = AsyncMock(return_value=KnowledgeContentSearchResult(matches=[], total_documents=0, next_offset=None))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeContentSearch.search", search):
        text = await _tools().search_knowledge_content(query="Umbrella Corp")

    assert text.startswith("No document contains this.")
    assert "File names are not searched" in text


def test_ranking_by_meaning_comes_with_the_document_tools_and_no_setting():
    assert "semantic_search" not in KnowledgeDocumentConfig.model_fields
    assert RANK_KNOWLEDGE_DOCUMENTS_TOOL in {tool.metadata.name for tool in _tools().to_tool_list()}


def _ranked(path: str, score: float, *passages: str) -> KnowledgeSemanticMatch:
    return KnowledgeSemanticMatch(
        summary=_summary(path),
        score=score,
        passages=[KnowledgeSemanticPassage(text=text, score=score) for text in passages],
    )


def _ranking(count: int, *, in_scope: int | None = None, unranked: int = 0, capped: bool = False):
    return KnowledgeSemanticRanking(
        matches=[_ranked(f"invoices/{index:03}.pdf", 0.9 - index / 1000, f"passage {index}") for index in range(count)],
        documents_in_scope=in_scope if in_scope is not None else count + unranked,
        unranked=unranked,
        capped=capped,
    )


async def _rank_tool(ranking: KnowledgeSemanticRanking | Exception, **arguments: object) -> tuple[str, AsyncMock]:
    rank = AsyncMock(side_effect=ranking) if isinstance(ranking, Exception) else AsyncMock(return_value=ranking)
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeSemanticSearch.rank", rank):
        text = await _tools().rank_knowledge_documents(query="liability cap", **arguments)
    return text, rank


@pytest.mark.asyncio
async def test_a_ranking_applies_the_profiles_glob_next_to_the_models_and_shows_passages_on_one_line():
    ranking = KnowledgeSemanticRanking(
        matches=[_ranked("invoices/2025/acme.pdf", 0.61, "| Haftung |\n| --- |\nbeschränkt auf  CHF 50'000", "x")],
        documents_in_scope=1,
        unranked=0,
        capped=False,
    )

    text, rank = await _rank_tool(ranking, path_glob="**/2025/**")

    assert rank.await_args.kwargs["path_globs"] == ["invoices/**", "**/2025/**"]
    assert rank.await_args.kwargs["budget"] is not None
    assert text.startswith("Documents 1-1 of 1 ranked, most similar first; the ranking ends here.")
    assert "Ranked 1 of the 1 documents in scope." in text
    assert "invoices-2025-acme.pdf | finance/invoices | invoices/2025/acme.pdf | - | 0.61" in text
    assert "  > Haftung beschränkt auf CHF 50'000" in text


@pytest.mark.asyncio
async def test_pages_are_cut_from_one_ranking_and_say_where_to_continue():
    first, _ = await _rank_tool(_ranking(40))
    second, _ = await _rank_tool(_ranking(40), offset=RANKING_PAGE_SIZE)

    assert first.startswith(f"Documents 1-{RANKING_PAGE_SIZE} of 40 ranked, most similar first; more with offset=15.")
    assert "invoices/000.pdf" in first
    assert "invoices/015.pdf" not in first
    assert second.startswith("Documents 16-30 of 40 ranked")
    assert "invoices/015.pdf" in second


@pytest.mark.asyncio
async def test_a_capped_ranking_says_it_holds_only_the_closest_and_counts_the_unranked():
    text, _ = await _rank_tool(_ranking(20, in_scope=2400, unranked=30, capped=True))

    assert "Ranked the 20 closest of the 2400 documents in scope; narrow with path_glob." in text
    assert "30 have no indexed passages and are not ranked at all" in text


@pytest.mark.asyncio
async def test_a_ranking_past_its_end_says_how_much_it_holds():
    text, _ = await _rank_tool(_ranking(7, unranked=2), offset=15)

    assert text.startswith("No ranked documents at offset 15: the ranking holds 7. Ranked 7 of the 9 documents")
    assert "2 have no indexed passages" in text


@pytest.mark.asyncio
async def test_an_unavailable_vector_store_fails_the_call_and_points_at_the_keyword_tools():
    problem = KnowledgeSemanticSearchUnavailableError(ConnectionError("Milvus down"))

    with pytest.raises(RuntimeError, match="unavailable right now.*search_knowledge_content"):
        await _rank_tool(problem)


@pytest.mark.asyncio
async def test_a_ranking_out_of_time_fails_the_call_and_points_at_the_keyword_tools():
    timeout = KnowledgeContentSearchTimeoutError(20)

    with pytest.raises(RuntimeError, match="did not finish within 20 s.*list_knowledge_documents"):
        await _rank_tool(timeout)


LEGAL = BucketNamespacePair(bucket_name="legal-bucket", namespace_name="contracts")


def _two_collections() -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[
            KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="Finance"),
            KnowledgeDocumentCollection(identifier="legal/contracts", collection=LEGAL, label="Legal"),
        ]
    )


def _legal_summary(path: str) -> KnowledgeDocumentSummary:
    return _summary(path).model_copy(update={"collection": LEGAL, "collection_name": "legal/contracts"})


@pytest.mark.parametrize("tool", ["list_knowledge_documents", "search_knowledge_content", "rank_knowledge_documents"])
def test_the_finding_tools_take_a_collection_and_reading_does_not(tool: str):
    tools = {tool.metadata.name: tool for tool in _tools().to_tool_list()}

    assert (
        "database/collection" in tools[tool].metadata.get_parameters_dict()["properties"]["collection"]["description"]
    )
    assert "collection" not in tools["read_knowledge_document"].metadata.get_parameters_dict()["properties"]


@pytest.mark.asyncio
async def test_a_listing_of_one_collection_lists_only_that_collection_with_the_glob_inside_it():
    listing = KnowledgeDocumentListing.from_summaries(
        [_legal_summary("2025/hooli.pdf"), _legal_summary("2024/hooli.pdf")]
    )
    list_documents = AsyncMock(return_value=listing)
    with (
        patch(SCOPE, AsyncMock(return_value=_two_collections())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", list_documents),
    ):
        text = await _tools().list_knowledge_documents(path_glob="2025/**", collection="legal/contracts")

    assert list_documents.await_args.args[0] == [LEGAL]
    assert text.startswith("Documents 1-1 of 1.")
    assert "| legal/contracts | 2025/hooli.pdf |" in text


@pytest.mark.asyncio
async def test_an_empty_collection_name_lists_every_collection():
    list_documents = AsyncMock(return_value=_listing("invoices/a.pdf"))
    with (
        patch(SCOPE, AsyncMock(return_value=_two_collections())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", list_documents),
    ):
        await _tools().list_knowledge_documents(path_glob="**", collection="")

    assert list_documents.await_args.args[0] == [FINANCE, LEGAL]


@pytest.mark.asyncio
async def test_a_ranking_of_one_collection_ranks_only_its_documents():
    rank = AsyncMock(return_value=_ranking(3))
    with (
        patch(SCOPE, AsyncMock(return_value=_two_collections())),
        patch(f"{TOOLS}.KnowledgeSemanticSearch.rank", rank),
    ):
        await _tools().rank_knowledge_documents(query="liability cap", collection="legal/contracts")

    assert rank.await_args.args[0] == [LEGAL]


@pytest.mark.asyncio
async def test_a_content_search_in_one_collection_searches_only_that_collection():
    search = AsyncMock(return_value=KnowledgeContentSearchResult(matches=[], total_documents=0, next_offset=None))
    with (
        patch(SCOPE, AsyncMock(return_value=_two_collections())),
        patch(f"{TOOLS}.KnowledgeContentSearch.search", search),
    ):
        await _tools().search_knowledge_content(query="Hooli", collection="finance/invoices", path_glob="**/*.pdf")

    assert search.await_args.args[0] == [FINANCE]
    assert search.await_args.kwargs["path_globs"] == ["**/*.pdf"]


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("list_knowledge_documents", {"path_glob": "**"}),
        ("search_knowledge_content", {"query": "Hooli"}),
        ("rank_knowledge_documents", {"query": "liability cap"}),
    ],
)
@pytest.mark.asyncio
async def test_a_collection_outside_the_scope_fails_the_call_naming_the_collections_in_scope(
    tool: str, arguments: dict[str, str]
):
    reader = AsyncMock(side_effect=AssertionError("nothing is read for a collection outside the scope"))
    with (
        patch(SCOPE, AsyncMock(return_value=_two_collections())),
        patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", reader),
        patch(f"{TOOLS}.KnowledgeContentSearch.search", reader),
        patch(f"{TOOLS}.KnowledgeSemanticSearch.rank", reader),
    ):
        tools = _tools()
        with pytest.raises(LookupError) as refused:
            await getattr(tools, tool)(collection="legal", **arguments)

    message = str(refused.value)
    assert message.startswith("No collection 'legal' in scope.")
    assert "finance/invoices (Finance), legal/contracts (Legal)" in message


def _document(path: str, start: int, text_length: int) -> KnowledgeDocument:
    end = min(start + READ_CHARACTERS, text_length)
    return KnowledgeDocument(
        summary=_summary(path, "doc-1"), text="x" * (end - start), text_length=text_length, start=start, end=end
    )


@pytest.mark.asyncio
async def test_reading_returns_one_part_and_says_where_to_continue():
    load = AsyncMock(return_value=_document("invoices/2025/acme.pdf", 0, 30_000))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        text = await _tools().read_knowledge_document(document_id="doc-1")

    assert load.await_args.args[1:] == ("doc-1", 0, READ_CHARACTERS)
    assert f"characters 0-{READ_CHARACTERS} of 30000. More with start={READ_CHARACTERS}." in text


@pytest.mark.asyncio
async def test_reading_shows_the_part_read_as_a_source_cited_like_the_knowledge_search_cites_it():
    load = AsyncMock(return_value=_document("invoices/2025/acme.pdf", 0, 100))
    tools = _tools()
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        text = await tools.read_knowledge_document(document_id="doc-1")

    read = tools.context.displayer.display_event.await_args.args[0]
    assert isinstance(read, KnowledgeDocumentReadEvent)
    assert (read.document_id, read.citation_id, read.content) == ("doc-1", CitationId.of("doc-1"), "x" * 100)
    assert f"Cite it as [{CitationId.of('doc-1')}], never by its id." in text


@pytest.mark.asyncio
async def test_reading_names_no_id_to_cite_when_the_run_does_not_cite():
    load = AsyncMock(return_value=_document("invoices/2025/acme.pdf", 0, 100))
    tools = _tools()
    tools.context.cite_sources = False
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        text = await tools.read_knowledge_document(document_id="doc-1")

    assert "Cite it as" not in text


@pytest.mark.asyncio
async def test_reading_a_document_outside_the_profiles_glob_is_refused():
    load = AsyncMock(return_value=_document("contracts/acme.pdf", 0, 100))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        tools = _tools()
        with pytest.raises(LookupError, match="No access"):
            await tools.read_knowledge_document(document_id="doc-1")


@pytest.mark.asyncio
async def test_reading_a_document_of_another_collection_is_refused_as_no_access():
    load = AsyncMock(side_effect=KnowledgeDocumentNotFoundError("doc-9", [FINANCE]))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        tools = _tools()
        with pytest.raises(LookupError, match="No access to a document with id doc-9"):
            await tools.read_knowledge_document(document_id="doc-9")


@pytest.mark.asyncio
async def test_reading_a_pending_document_says_it_is_still_being_ingested():
    load = AsyncMock(side_effect=KnowledgeDocumentPendingError("doc-1", FINANCE))
    with patch(SCOPE, AsyncMock(return_value=_scope())), patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load):
        tools = _tools()
        with pytest.raises(LookupError, match="still being ingested"):
            await tools.read_knowledge_document(document_id="doc-1")


def _scope_config(narrow: bool) -> DocumentToolsConfig:
    from swiss_ai_hub.core.persistence import MilvusVectorStoreConfig

    from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_config import KnowledgeToolConfig
    from swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_source import KnowledgeToolSource

    store = MilvusVectorStoreConfig(collection_name="finance", index_namespaces=["invoices"])
    return _config().model_copy(
        update={
            "knowledge_tool": KnowledgeToolConfig(sources=[KnowledgeToolSource(vector_store=store)]),
            "knowledge_documents": KnowledgeDocumentConfig(enabled=True, narrow_references=narrow, path_glob="**"),
        }
    )


@pytest.mark.parametrize(
    ("narrow", "expected"), [(True, ["finance/invoices"]), (False, ["finance/invoices", "hr/policies"])]
)
def test_a_reference_adds_a_collection_unless_the_profile_narrows(narrow: bool, expected: list[str]):
    from swiss_ai_hub.core.events.agent import KnowledgeReference

    from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope

    live = {"finance": ["invoices"], "hr": ["policies"]}
    reference = KnowledgeReference(database="hr", namespace="policies")
    with (
        patch(
            "swiss_ai_hub.agent.capabilities.knowledge.knowledge_tool_scope.UserScopedRetrievers.namespaces_of",
            side_effect=lambda database: live.get(database, []),
        ),
        patch(
            "swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope.KnowledgeCollectionResolver.pair_of",
            side_effect=lambda ref: BucketNamespacePair(bucket_name=ref.database, namespace_name=ref.namespace),
        ),
        patch(
            "swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope.KnowledgeCollectionLabel.of_reference",
            return_value="label",
        ),
    ):
        scope = KnowledgeDocumentScope.of(_scope_config(narrow), [reference], None, "en")

    assert [entry.identifier for entry in scope.collections] == expected
    assert scope.ignored == ([reference] if narrow else [])


def test_the_scope_names_collections_the_user_may_not_read():
    scope = KnowledgeDocumentRunScope(collections=[], refused=["Sample Knowledge / Restricted Docs"])

    assert "no access: Sample Knowledge / Restricted Docs" in scope.describe()
    assert "already shown" in scope.describe()
    assert "tell the user" not in scope.describe()


def test_a_scope_without_refusals_says_nothing_about_access():
    assert "access" not in KnowledgeDocumentRunScope(collections=[]).describe()
