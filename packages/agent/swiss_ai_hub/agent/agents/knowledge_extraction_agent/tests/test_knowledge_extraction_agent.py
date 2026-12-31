"""The Knowledge Extraction Agent reads every document in the profile's scope by default, narrowed only by the places
the user names, or, with discovery, lets the model find the documents; it extracts within the profile's limits, a "yes"
to a sample extracts the whole selection, and it answers with the table; whatever goes wrong before a table exists
ends in a clear answer."""

import json
import re
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    CompleteConversationEvent,
    ConversationContextualizedEvent,
    ExtractRecordsEvent,
    KnowledgeReference,
    LLMStopEvent,
    RecordsExtractedEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolLoopFinishedEvent,
    ToolLoopMode,
    ToolLoopState,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.form import Checkbox, InputText, VectorStoreInput
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentAttribute,
    DocumentAttributeCondition,
    DocumentMetadataFilter,
    DocumentType,
    ExtractedTableMarkup,
    KnowledgeDocumentCriteria,
    KnowledgeDocumentListing,
    KnowledgeDocumentSelection,
    KnowledgeDocumentSummary,
    LLMConfig,
    PathDateRange,
    RecordField,
    RecordSchema,
)
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_answer import ROWS_PER_CHUNK
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form import ExtractionRequestForm
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form_request_event import (
    ExtractionRequestFormRequestEvent,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.extraction_request_form_response_event import (
    ExtractionRequestFormResponseEvent,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent import KnowledgeExtractionAgent
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent_config import (
    KnowledgeExtractionAgentConfig,
)
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_call import SelectionCall
from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback_criteria import SelectionFallbackCriteria
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_arguments import ExtractRecordsArguments
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_form import FORM, ExtractionForm
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_parts import ExtractionRequestParts
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_plain_answer import (
    ExtractionRequestPlainAnswer,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_config import RecordExtractionConfig
from swiss_ai_hub.agent.capabilities.record_extraction.sample_awaiting_confirmation import SampleAwaitingConfirmation
from swiss_ai_hub.agent.capabilities.record_extraction.selection_facets import SelectionFacets
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
LOCALES = ("en", "de", "fr", "it")
SCOPE_OF = "swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent.KnowledgeDocumentScope.of"
FINANCE = BucketNamespacePair(bucket_name="finance-db", namespace_name="invoices")
CONTRACTS = KnowledgeReference(database="legal", namespace="contracts")
SELECT = "select_knowledge_documents"
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"


def _discovering(discovery: bool) -> KnowledgeDocumentConfig:
    return KnowledgeDocumentConfig(discovery=discovery)


def _config(**fields: Any) -> KnowledgeExtractionAgentConfig:
    """A profile that asks the user to confirm, as every profile did before the form became a switch."""
    return KnowledgeExtractionAgentConfig(
        agent_id="extraction-test",
        name=LocaleString(en="Extraction"),
        description=LocaleString(en="Extraction fixture"),
        llm=LLMConfig(model_name="text-generation/dummy"),
        **{"record_extraction": RecordExtractionConfig(confirm_request=True), **fields},
    )


def _scope(*, ignored: list[KnowledgeReference] | None = None, empty: bool = False) -> KnowledgeDocumentRunScope:
    collections = (
        []
        if empty
        else [KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="Finance")]
    )
    return KnowledgeDocumentRunScope(collections=collections, restricting_glob="invoices/**", ignored=ignored or [])


def _event(*messages: ChatMessage, references: list[KnowledgeReference] | None = None) -> UserMessageEvent:
    return UserMessageEvent(
        messages=list(messages), user=fake_user(), locale="en", knowledge_references=references or [CONTRACTS]
    )


def _ctx() -> ConversationContextualizedEvent:
    return ConversationContextualizedEvent(history=[], query="Hardware lines on the 2025 Acme bills")


def _displayer() -> MagicMock:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_chunk = AsyncMock()
    return displayer


def _select(call_id: str, path_glob: str) -> ToolCallApprovedEvent:
    return ToolCallApprovedEvent(
        tool_call_id=call_id,
        name=SELECT,
        arguments={"any_of": [{"path_glob": path_glob}], "fields": "item, amount", "instructions": "only hardware"},
        kind="function",
    )


def _result(call_id: str, is_error: bool = False, name: str = SELECT) -> ToolResultEvent:
    return ToolResultEvent(tool_call_id=call_id, name=name, content="Selected documents: 2.", is_error=is_error)


def _document(path: str) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path,
        collection=BucketNamespacePair(bucket_name="finance", namespace_name="invoices"),
        collection_name="finance/invoices",
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
    )


class _Thread:
    """The conversation's thread context, in memory."""

    def __init__(self) -> None:
        self.values: dict[str, Any] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = value

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)

    async def pop(self, key: str, default: Any = None) -> Any:
        return self.values.pop(key, default)

    async def set_if_absent(self, key: str, value: Any) -> bool:
        if key in self.values:
            return False
        self.values[key] = value
        return True


def _decided(iteration: int, *call_ids: str) -> ToolCallsDecidedEvent:
    state = ToolLoopState(messages=[], mode=ToolLoopMode.GATHER, iteration=iteration)
    return ToolCallsDecidedEvent(state=state, tool_call_ids=list(call_ids))


def test_the_blueprint_validates_and_offers_the_document_tools_and_the_selection():
    KnowledgeExtractionAgent.validate_workflow(KnowledgeExtractionAgentConfig)

    assert KnowledgeExtractionAgent.tools.names() == [
        "list_knowledge_documents",
        "search_knowledge_content",
        "read_knowledge_document",
        "rank_knowledge_documents",
        SELECT,
    ]
    assert "continue_extraction" not in KnowledgeExtractionAgent.tools.names()


def test_the_profile_form_offers_only_discovery_and_the_path_glob_for_documents():
    """The document types moved into the Instruction section, as one type (#573, step 7)."""
    form = KnowledgeExtractionAgentConfig.as_form()

    assert isinstance(form.knowledge_documents.discovery, Checkbox)
    assert isinstance(form.knowledge_documents.path_glob, InputText)
    assert form.knowledge_documents.document_types == []
    assert _config().knowledge_documents.document_types == []
    assert KnowledgeDocumentConfig.as_form().document_types == []
    for fixed in (
        form.knowledge_documents.enabled,
        form.knowledge_documents.narrow_references,
        form.knowledge_tool.every_readable_collection,
    ):
        assert isinstance(fixed, bool)
    assert {"knowledge_documents", "knowledge_tool"} <= set(form.get_configurable_fields())
    assert isinstance(form.knowledge_tool.sources[0].vector_store, VectorStoreInput)
    assert _config().knowledge_documents.discovery is False
    assert "discovery" not in KnowledgeExtractionAgentConfig.model_fields
    assert KnowledgeDocumentConfig.as_form().discovery is False


@pytest.mark.asyncio
async def test_the_instructions_name_the_scope_ahead_of_the_clients_prompt_and_earlier_tables_shrink():
    earlier = f"{ExtractedTableMarkup.wrap('| a |', rows=7)}\n\nSummary"
    event = _event(
        ChatMessage(role=MessageRole.SYSTEM, content="Client prompt."),
        ChatMessage(role=MessageRole.USER, content="first"),
        ChatMessage(role=MessageRole.ASSISTANT, content=earlier),
        ChatMessage(role=MessageRole.USER, content="same for 2024"),
    )

    with patch(SCOPE_OF, return_value=_scope()):
        request = await KnowledgeExtractionAgent().contextualize_step(event, agent_config=_config(), t=T)

    head = request.history[0].content
    assert "finance/invoices (Finance); only paths matching 'invoices/**'" in head
    assert head.index("select_knowledge_documents") < head.index("Client prompt.")
    assert request.history[2].content == "[A table of 7 extracted rows was shown here.]\n\nSummary"


@pytest.mark.asyncio
async def test_a_follow_up_keeps_the_request_it_refers_to_behind_a_long_answer_when_no_input_limit_is_set():
    long_answer = "| item | amount |\n" + "| Laptop X1 Carbon with docking station | 1900.00 |\n" * 400
    event = _event(
        ChatMessage(role=MessageRole.USER, content="Hardware lines on the 2025 Acme bills: item, amount."),
        ChatMessage(role=MessageRole.ASSISTANT, content=long_answer),
        ChatMessage(role=MessageRole.USER, content="Now the same for 2024."),
    )

    with patch(SCOPE_OF, return_value=_scope()):
        request = await KnowledgeExtractionAgent().contextualize_step(event, agent_config=_config(), t=T)

    assert [message.content for message in request.history[1:]] == [
        "Hardware lines on the 2025 Acme bills: item, amount.",
        long_answer,
        "Now the same for 2024.",
    ]


@pytest.mark.asyncio
async def test_the_model_is_told_to_search_exact_names_by_keyword_and_described_documents_by_meaning():
    with patch(SCOPE_OF, return_value=_scope()):
        request = await KnowledgeExtractionAgent().contextualize_step(
            _event(ChatMessage(role=MessageRole.USER, content="Liability caps")), agent_config=_config(), t=T
        )

    head = request.history[0].content
    assert "When it names exact things" in head
    assert "rank_knowledge_documents ranks every document in scope by meaning" in head
    assert "Start with rank_knowledge_documents" not in head
    assert "A ranking is not a filter" in head
    assert "exact keywords and semantic keywords" in head
    assert "Relevance is about the document, never about its rows" in head
    assert "only paths matching 'invoices/**'" in head


@pytest.mark.asyncio
async def test_without_a_readable_collection_the_agent_says_so_instead_of_looping():
    with patch(SCOPE_OF, return_value=_scope(empty=True)):
        answer = await KnowledgeExtractionAgent().discover_step(
            _ctx(),
            _event(),
            agent_config=_config(),
            displayer=_displayer(),
            t=T,
            thread=_Thread(),
            run_context=_Thread(),
        )

    assert isinstance(answer, CompleteConversationEvent)
    assert "no knowledge collection" in answer.stop.output_messages[-1].content


@pytest.mark.asyncio
async def test_with_discovery_the_confirmed_request_gathers_with_the_messages_references():
    loop, ask, _ = await _discover(_reading(), discovery=True)

    assert (loop.mode, loop.knowledge_references) == (ToolLoopMode.GATHER, [CONTRACTS])
    assert loop.hands_back_results is False
    assert [message.role for message in loop.history[-2:]] == [MessageRole.ASSISTANT, MessageRole.USER]
    assert "**Filter Condition:** only Hooli hardware" in loop.history[-1].content
    ask.assert_awaited_once()


class TestUnasked:
    """Without the switch, or when another agent asks, the request is extracted as read and stated above the table."""

    @pytest.mark.asyncio
    async def test_without_the_switch_the_request_is_extracted_as_read_without_a_form(self):
        run_context = _Thread()
        request, ask, _ = await _discover(_reading(), asks=False, answer=None, run_context=run_context)

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.fields, request.instructions) == ("item, amount", "only Hooli hardware")
        as_read = _reading().model_copy(update={"profile_condition": ProfileCondition()})
        assert await ExtractionRequestForm.confirmed(run_context) == as_read
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_run_another_agent_asked_is_not_asked_back_even_with_the_switch_on(self):
        run_context = _Thread()
        await run_context.set("delegated_by", {"tool_call_id": "caller-call"})

        request, _, _ = await _discover(_reading(), answer=None, run_context=run_context)

        assert isinstance(request, ExtractRecordsEvent)

    @pytest.mark.asyncio
    async def test_with_discovery_the_search_reads_the_request_as_understood(self):
        loop, _, _ = await _discover(_reading(), discovery=True, asks=False, answer=None)

        assert (loop.mode, loop.knowledge_references, loop.hands_back_results) == (
            ToolLoopMode.GATHER,
            [CONTRACTS],
            False,
        )
        assert [message.content for message in loop.history[-2:]][0] == "**Request as understood:**"
        assert "**Filter Condition:** only Hooli hardware" in loop.history[-1].content

    @pytest.mark.asyncio
    async def test_a_place_holding_nothing_is_answered_without_a_form(self):
        place = RequestedLocation(collection=None, path_glob="contracts/**", path_regex=None)

        answer, _, _ = await _discover(_reading(place), asks=False, answer=None)

        assert "`contracts/**`" in answer.stop.output_messages[-1].content

    @pytest.mark.parametrize("asks", [False, True])
    @pytest.mark.asyncio
    async def test_a_request_only_for_types_outside_the_profile_reads_nothing_and_says_so(self, asks: bool):
        scope = _scope().model_copy(update={"restricting_types": [DocumentType.CONTRACT]})
        reading = _reading().model_copy(update={"document_types": [DocumentType.INVOICE]})

        answer, _, _ = await _discover(reading, scope=scope, asks=asks, answer=None, message="all invoices from Hooli")

        assert isinstance(answer.stop, LLMStopEvent)
        assert "does not read invoice" in answer.stop.output_messages[-1].content

    @pytest.mark.parametrize("discovery", [False, True])
    @pytest.mark.asyncio
    async def test_the_table_is_answered_below_the_request_as_understood(self, discovery: bool):
        run_context = _Thread()
        await ExtractionRequestForm.confirm(run_context, _reading())
        extracted = RecordsExtractedEvent(extraction_id="x", table="| a |", summary="**Files:** 1", row_count=1)
        displayer = _displayer()

        with patch(SCOPE_OF, return_value=_scope()):
            request = await KnowledgeExtractionAgent().complete_step(
                extracted,
                _ctx(),
                _event(),
                agent_config=_config(knowledge_documents=_discovering(discovery)),
                displayer=displayer,
                t=T,
                run_context=run_context,
            )

        streamed = request.stop.output_messages[-1].content
        understood = streamed.split("\n\n")[0].splitlines()
        assert understood[:3] == [
            "**Request as understood:**",
            "- **Collections:** Finance",
            "- **Location:** all documents in scope",
        ]
        assert "- **Filter Condition:** only Hooli hardware" in understood
        assert ("searched for with the keywords" in streamed) is discovery
        assert streamed.index("**Request as understood:**") < streamed.index("| a |") < streamed.index("**Files:** 1")
        assert request.answer.output_messages[-1].content.startswith("**Request as understood:**")


def test_the_last_successful_selection_wins_by_the_loops_own_order():
    calls = [_select("c1", "first/**"), _select("c2", "second/**"), _select("c3", "third/**")]
    decided = [_decided(0, "c1"), _decided(1, "c3", "c2")]
    results = [_result("c1"), _result("c2"), _result("c3", is_error=True)]

    selection = SelectionCall.last(decided, list(reversed(calls)), results)

    assert selection.any_of[0].path_glob == "second/**"


def test_no_successful_selection_is_none():
    assert SelectionCall.last([_decided(0, "c1")], [_select("c1", "x/**")], [_result("c1", is_error=True)]) is None
    assert SelectionCall.last(None, None, None) is None


@pytest.mark.asyncio
async def test_the_selection_is_extracted_with_the_users_fields_and_notices():
    finished = ToolLoopFinishedEvent(stopped_early=True)
    with patch(SCOPE_OF, return_value=_scope(ignored=[CONTRACTS])):
        request = await KnowledgeExtractionAgent().plan_step(
            finished,
            _ctx(),
            _event(),
            agent_config=_config(),
            displayer=_displayer(),
            t=T,
            run_context=_Thread(),
            decided=[_decided(0, "c1")],
            calls=[_select("c1", "invoices/2025/**")],
            results=[_result("c1")],
        )

    assert isinstance(request, ExtractRecordsEvent)
    assert (request.fields, request.instructions, request.collections) == ("item, amount", "only hardware", [FINANCE])
    assert request.cut_short is True
    assert any("stopped at its limit" in notice for notice in request.notices)
    assert any("legal/contracts" in notice for notice in request.notices)


@pytest.mark.asyncio
async def test_the_confirmed_exact_keywords_order_the_documents_when_the_selection_names_none():
    run_context = _Thread()
    await ExtractionRequestForm.confirm(run_context, _reading(calculation="the sum of all amounts"))
    with patch(SCOPE_OF, return_value=_scope()):
        request = await KnowledgeExtractionAgent().plan_step(
            ToolLoopFinishedEvent(stopped_early=False),
            _ctx(),
            _event(),
            agent_config=_config(),
            displayer=_displayer(),
            t=T,
            run_context=run_context,
            decided=[_decided(0, "c1")],
            calls=[_select("c1", "invoices/2025/**")],
            results=[_result("c1")],
        )

    assert request.document_terms == "Hooli"
    assert request.notices[0].startswith("I don't calculate the sum of all amounts.")


@pytest.mark.parametrize(
    ("stopped_early", "tool_loop", "expected"),
    [
        (False, ToolLoopConfig(), "could not tell which documents"),
        (True, ToolLoopConfig(), "reached its limit"),
        (False, ToolLoopConfig(disable_tools=True, disabled_tools=[SELECT]), "switched off selecting"),
    ],
)
@pytest.mark.asyncio
async def test_no_selection_ends_with_why(stopped_early: bool, tool_loop: ToolLoopConfig, expected: str):
    with patch(SCOPE_OF, return_value=_scope()):
        answer = await KnowledgeExtractionAgent().plan_step(
            ToolLoopFinishedEvent(stopped_early=stopped_early),
            _ctx(),
            _event(),
            agent_config=_config(tool_loop=tool_loop),
            displayer=_displayer(),
            t=T,
            run_context=_Thread(),
        )

    assert expected in answer.stop.output_messages[-1].content


@pytest.mark.asyncio
async def test_the_table_is_streamed_in_parts_and_follow_ups_see_only_the_summary():
    rows = "\n".join(f"| a.pdf | row {index} |" for index in range(120))
    table = ExtractedTableMarkup.wrap(f"| Path | item |\n| --- | --- |\n{rows}", rows=120)
    extracted = RecordsExtractedEvent(extraction_id="x", table=table, summary="**Files:** 1", row_count=120)
    displayer = _displayer()

    request = await KnowledgeExtractionAgent().complete_step(
        extracted, _ctx(), _event(), agent_config=_config(), displayer=displayer, t=T, run_context=_Thread()
    )

    streamed = "".join(call.args[0] for call in displayer.display_chunk.await_args_list)
    assert displayer.display_chunk.await_count == 4
    assert all(len(call.args[0].splitlines()) <= ROWS_PER_CHUNK + 1 for call in displayer.display_chunk.await_args_list)
    assert isinstance(request.stop, LLMStopEvent)
    assert request.stop.output_messages[-1].content == streamed
    assert streamed.endswith("**Files:** 1")
    assert request.answer.output_messages[-1].content == "**Files:** 1"


@pytest.mark.asyncio
async def test_a_model_that_searched_but_never_selected_is_asked_for_the_selection_once():
    from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_arguments import ExtractRecordsArguments

    search = ToolCallApprovedEvent(
        tool_call_id="c1", name="search_knowledge_content", arguments={"query": "ACME AG"}, kind="function"
    )
    found = ToolResultEvent(tool_call_id="c1", name="search_knowledge_content", content="Documents 1-3 of 3 ...")
    stated = ExtractRecordsArguments(any_of=[{"content_query": "ACME AG"}], fields="item, amount")
    ask = AsyncMock(return_value=stated)
    with (
        patch(SCOPE_OF, return_value=_scope()),
        patch(
            "swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent.SelectionFallback.ask", ask
        ),
    ):
        request = await KnowledgeExtractionAgent().plan_step(
            ToolLoopFinishedEvent(),
            _ctx(),
            _event(),
            agent_config=_config(),
            displayer=_displayer(),
            t=T,
            run_context=_Thread(),
            decided=[_decided(0, "c1")],
            calls=[search],
            results=[found],
        )

    assert isinstance(request, ExtractRecordsEvent)
    assert request.selection.any_of[0].content_query == "ACME AG"
    assert ask.await_args.args[1:3] == ([search], [found])


def test_the_fallback_reads_every_search_with_its_result_once():
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback import SelectionFallback

    call = ToolCallApprovedEvent(
        tool_call_id="c1", name="list_knowledge_documents", arguments={"path_glob": "**"}, kind="function"
    )
    result = ToolResultEvent(tool_call_id="c1", name="list_knowledge_documents", content="x" * 2000)

    transcript = SelectionFallback._transcript([call, call], [result])

    assert transcript.count("list_knowledge_documents") == 1
    assert transcript.startswith('list_knowledge_documents({"path_glob": "**"}):')
    assert len(transcript) < 700


async def _stopped_search(selection: ExtractRecordsArguments | None) -> tuple[Any, AsyncMock]:
    search = ToolCallApprovedEvent(
        tool_call_id="c1", name="search_knowledge_content", arguments={"query": "liability"}, kind="function"
    )
    ask = AsyncMock(return_value=selection)
    with (
        patch(SCOPE_OF, return_value=_scope()),
        patch(
            "swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent.SelectionFallback.ask", ask
        ),
    ):
        answer = await KnowledgeExtractionAgent().plan_step(
            ToolLoopFinishedEvent(stopped_early=True),
            _ctx(),
            _event(),
            agent_config=_config(),
            displayer=_displayer(),
            t=T,
            run_context=_Thread(),
            calls=[search],
            results=[ToolResultEvent(tool_call_id="c1", name="search_knowledge_content", content="3 documents")],
        )
    return answer, ask


@pytest.mark.asyncio
async def test_a_search_stopped_at_its_limit_selects_by_folder_and_is_not_marked_incomplete():
    found = ExtractRecordsArguments(
        any_of=[{"path_glob": "contracts/**"}], fields="supplier, liability cap", instructions="cap below EUR 100k"
    )

    request, ask = await _stopped_search(found)

    ask.assert_awaited_once()
    assert ask.await_args.args[8] is True
    assert isinstance(request, ExtractRecordsEvent)
    assert (request.instructions, request.cut_short) == ("cap below EUR 100k", False)
    assert any("selected by folder" in notice for notice in request.notices)
    assert not any("may be missing" in notice for notice in request.notices)


@pytest.mark.asyncio
async def test_a_stopped_search_that_found_nothing_still_says_so():
    answer, ask = await _stopped_search(None)

    ask.assert_awaited_once()
    assert "reached its limit" in answer.stop.output_messages[-1].content


async def _ask_fallback(answer: Any, stopped_early: bool = False) -> tuple[ExtractRecordsArguments | None, AsyncMock]:
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback import SelectionFallback

    predict = AsyncMock(return_value=answer)
    llm = MagicMock()
    llm.model_copy.return_value.astructured_predict = predict
    llm_config = MagicMock()
    llm_config.cost_reporting_llm.return_value.__aenter__ = AsyncMock(return_value=llm)
    llm_config.cost_reporting_llm.return_value.__aexit__ = AsyncMock(return_value=None)
    selection = await SelectionFallback.ask(
        "contracts with a liability cap below EUR 100,000",
        [_select("s1", "contracts/**")],
        [_result("s1")],
        _scope(),
        llm_config,
        _displayer(),
        None,
        T,
        stopped_early,
    )
    return selection, predict


@pytest.mark.asyncio
async def test_the_fallback_extracts_nothing_when_the_model_says_nothing_matches():
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback_answer import SelectionFallbackAnswer

    answer = SelectionFallbackAnswer(any_of=[{"content_query": "Umbrella"}], fields="item", nothing_matches=True)

    selection, _ = await _ask_fallback(answer)

    assert selection is None


def test_the_fallback_cannot_select_documents_by_the_ids_its_searches_showed():
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback_answer import SelectionFallbackAnswer

    schema = json.dumps(SelectionFallbackAnswer.model_json_schema())

    assert "document_ids" not in schema
    assert "content_query" in schema


@pytest.mark.parametrize(
    ("stopped_early", "expected"),
    [
        (False, KnowledgeDocumentCriteria(path_glob="contracts/**", content_query="Molina")),
        (True, KnowledgeDocumentCriteria(path_glob="contracts/**")),
    ],
)
@pytest.mark.asyncio
async def test_after_a_stopped_search_the_fallback_keeps_only_folders_and_paths(stopped_early: bool, expected: Any):
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback_answer import SelectionFallbackAnswer

    answer = SelectionFallbackAnswer(
        any_of=[{"path_glob": "contracts/**", "content_query": "Molina"}],
        fields="supplier, liability cap",
        instructions="cap below EUR 100,000",
    )

    selection, predict = await _ask_fallback(answer, stopped_early)

    assert selection is not None
    assert selection.any_of == [expected]
    assert selection.instructions == "cap below EUR 100,000"
    assert predict.await_args.kwargs["stopped"] is stopped_early


@pytest.mark.asyncio
async def test_a_stopped_search_without_a_folder_selects_every_document_in_scope():
    from swiss_ai_hub.agent.agents.knowledge_extraction_agent.selection_fallback_answer import SelectionFallbackAnswer

    answer = SelectionFallbackAnswer(any_of=[{"content_query": "liability cap"}], fields="supplier, liability cap")

    selection, _ = await _ask_fallback(answer, stopped_early=True)

    assert selection is not None
    assert selection.any_of == [KnowledgeDocumentCriteria()]


def test_the_fallback_prompt_asks_for_folders_only_after_a_stopped_search():
    from llama_index.core.prompts.rich import RichPromptTemplate

    prompt = RichPromptTemplate(T("agent.knowledge_extraction_agent.prompt.select_now"))
    rendered = {
        stopped: prompt.format(request="r", scope="s", transcript="t", stopped=stopped) for stopped in (False, True)
    }

    assert "Select by folder and path only" in rendered[True]
    assert "Select by folder and path only" not in rendered[False]
    assert "document_ids" not in rendered[True]


def _reading(
    *locations: RequestedLocation,
    is_table_request: bool = True,
    confirms_sample: bool = False,
    calculation: str | None = None,
    document_kind: str | None = None,
    document_condition: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=is_table_request,
        confirms_sample=confirms_sample,
        locations=list(locations),
        fields="item, amount",
        document_condition=document_condition,
        period_start=period_start,
        period_end=period_end,
        instructions="only Hooli hardware",
        calculation=calculation,
        document_kind=document_kind,
        row_terms="Laptop|Server",
        document_terms="Hooli",
    )


YEAR_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
PERIOD_WORDS = "dated between 2025-01-01 and 2025-12-31"


def _dated_reading(*locations: RequestedLocation, document_condition: str | None = None) -> ExtractionRequestAnswer:
    return _reading(
        *locations, document_condition=document_condition, period_start="2025-01-01", period_end="2025-12-31"
    )


FOLDER = "invoices/einvoices/zugferd"
NAMED = "zugferd_2p0_EXTENDED_Warenrechnung.pdf"
NAMED_FILES = (
    f"{FOLDER}/{NAMED}",
    f"{FOLDER}/EN16931_Einfach.pdf",
    "invoices/acme/acme invoice 42.pdf",
    "invoices/Rechnung.pdf",
)


def _listing(*paths: str) -> KnowledgeDocumentListing:
    documents = [
        _document(path).model_copy(update={"collection": FINANCE})
        for path in paths
        or ("invoices/2024/q1/a.pdf", "invoices/2024/q2/b.pdf", "invoices/2025/q1/c.pdf", "other/2026/d.pdf")
    ]
    return KnowledgeDocumentListing.from_summaries(documents)


async def _awaiting(thread: _Thread) -> None:
    request = ExtractRecordsEvent(
        selection=KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()]),
        fields="item, amount",
        collections=[FINANCE],
    )
    schema = RecordSchema(fields=[RecordField(name="item", type="string", description="The billed item.")])
    await SampleAwaitingConfirmation.of(request, schema, 150).save(thread, "extraction-test")


AS_UNDERSTOOD = json.dumps({key: {"type": "option", "option_index": 0} for key in ("where", "rows", "columns")})


async def _discover(
    reading: ExtractionRequestAnswer | None,
    *,
    discovery: bool = False,
    thread: _Thread | None = None,
    listing: KnowledgeDocumentListing | None = None,
    scope: KnowledgeDocumentRunScope | None = None,
    message: str = "Hooli hardware",
    answer: str | None = AS_UNDERSTOOD,
    reread: ExtractionRequestAnswer | None = None,
    earlier: tuple[ChatMessage, ...] = (),
    asks: bool = True,
    run_context: _Thread | None = None,
    references: list[KnowledgeReference] | None = None,
) -> tuple[Any, AsyncMock, AsyncMock]:
    """The discover step, and, when it asks the request form, the confirm step with the given answer; `asks` is the
    profile's switch."""
    ask = AsyncMock(side_effect=[reading, reread])
    list_documents = AsyncMock(return_value=listing or _listing())
    history = [*earlier, ChatMessage(role=MessageRole.USER, content=message)]
    ctx = ConversationContextualizedEvent(history=history, query=message)
    run_context = run_context or _Thread()
    agent_config = _config(
        knowledge_documents=_discovering(discovery), record_extraction=RecordExtractionConfig(confirm_request=asks)
    )
    with (
        patch(SCOPE_OF, return_value=scope or _scope()),
        patch(f"{WHOLE}.ExtractionRequestReading.ask", ask),
        patch(f"{WHOLE}.KnowledgeDocumentReader.list_documents", list_documents),
    ):
        step = await KnowledgeExtractionAgent().discover_step(
            ctx,
            _event(references=references),
            agent_config=agent_config,
            displayer=_displayer(),
            t=T,
            thread=thread or _Thread(),
            run_context=run_context,
        )
        if isinstance(step, ExtractionRequestFormRequestEvent) and answer is not None:
            response = ExtractionRequestFormResponseEvent(response=answer, request_event=step)
            step = await KnowledgeExtractionAgent().confirm_request_step(
                response,
                ctx,
                _event(references=references),
                agent_config=agent_config,
                displayer=_displayer(),
                t=T,
                run_context=run_context,
            )
    return step, ask, list_documents


class TestWholeScope:
    @pytest.mark.asyncio
    async def test_without_discovery_every_document_in_scope_is_extracted_with_the_requests_reading(self):
        references = [KnowledgeReference(database="finance", namespace="invoices"), CONTRACTS]
        request, ask, list_documents = await _discover(
            _reading(), scope=_scope(ignored=[CONTRACTS]), references=references
        )

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection == KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()])
        assert (request.fields, request.instructions, request.row_terms, request.document_terms) == (
            "item, amount",
            "only Hooli hardware",
            "Laptop|Server",
            "Hooli",
        )
        assert (request.collections, request.confirmed, request.cut_short) == ([FINANCE], False, False)
        assert any("legal/contracts" in notice for notice in request.notices)
        assert list_documents.await_args.args[0] == [FINANCE]
        assert ask.await_args.args[4] is False
        assert any(line.startswith("**By folder:**") for line in ask.await_args.args[2])

    @pytest.mark.asyncio
    async def test_a_reference_outside_the_profile_alone_reads_nothing_and_says_so(self):
        completed, ask, list_documents = await _discover(
            _reading(), scope=_scope(ignored=[CONTRACTS]), references=[CONTRACTS]
        )

        assert isinstance(completed, CompleteConversationEvent)
        assert "`legal/contracts`" in completed.model_dump_json()
        ask.assert_not_awaited()
        list_documents.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("asks", [True, False])
    async def test_a_collection_outside_the_profile_reads_nothing_and_asks_nothing(self, asks: bool):
        completed, _, _ = await _discover(
            _reading().model_copy(update={"outside_collections": ["contracts"]}),
            message="hardware from the collection contracts",
            asks=asks,
        )

        assert isinstance(completed, CompleteConversationEvent)
        assert "`contracts`" in completed.model_dump_json()

    @pytest.mark.asyncio
    async def test_the_form_says_that_an_unclear_name_is_not_a_collection_it_reads(self):
        form, _, _ = await _discover(
            _reading().model_copy(update={"outside_collections": ["contracts"]}),
            message="hardware from contracts",
            answer=None,
        )

        assert isinstance(form, ExtractionRequestFormRequestEvent)
        assert "`contracts` is not a collection this agent reads" in form.question

    @pytest.mark.asyncio
    async def test_the_document_condition_reaches_the_extraction(self):
        request, _, _ = await _discover(_reading(document_condition="from Hooli"))

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.document_condition, request.instructions) == ("from Hooli", "only Hooli hardware")

    @pytest.mark.asyncio
    async def test_a_period_reaches_the_selection_and_the_condition_stays_the_users(self):
        request, _, _ = await _discover(_dated_reading(document_condition="from Hooli"))

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria()], path_date_range=YEAR_2025
        )
        assert request.document_condition == "from Hooli"

    @pytest.mark.asyncio
    async def test_without_a_period_the_selection_has_no_date_range(self):
        request, _, _ = await _discover(_reading(document_condition="from Hooli"))

        assert request.selection.path_date_range is None

    @pytest.mark.asyncio
    async def test_without_a_document_condition_the_extraction_is_as_before(self):
        request, _, _ = await _discover(_reading())

        assert request.document_condition is None

    @pytest.mark.asyncio
    async def test_a_named_place_narrows_the_scope_by_path(self):
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)

        request, _, _ = await _discover(_reading(location))

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_a_year_folder_the_first_reading_made_of_the_period_is_widened_before_the_form(self):
        """e2e N1: "invoice totals 2025" read as invoices/2025/** plus the period left out every undated invoice."""
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)

        form, _, _ = await _discover(_dated_reading(location), message="invoice totals 2025", answer=None)
        request, _, _ = await _discover(_dated_reading(location), message="invoice totals 2025")

        assert "- **Location:** invoices/**" in form.question
        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria(path_glob="invoices/**")], path_date_range=YEAR_2025
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("glob", "named", "widened"),
        [
            (
                "invoices/2025/**",
                "invoices/acme/credit_note_2025.pdf",
                [KnowledgeDocumentCriteria(path_glob="invoices/**")],
            ),
            ("2025/**", "other/report_2025.pdf", []),
        ],
        ids=["folder-widened", "whole-scope"],
    )
    async def test_a_widened_year_folder_is_kept_next_to_a_file_the_message_names(
        self, glob: str, named: str, widened: list[KnowledgeDocumentCriteria]
    ):
        """Review C1: widened first, the place held the named file and was dropped as the folder made of it, so only
        the file was read, fewer documents than the model's own glob."""
        name = named.rsplit("/", 1)[-1]
        listing = _listing("invoices/2025/b.pdf", "2025/x.pdf", "invoices/acme/g.pdf", named)
        scope = _scope().model_copy(update={"restricting_glob": None})
        reading = _dated_reading(RequestedLocation(collection=None, path_glob=glob, path_regex=None))

        request, _, _ = await _discover(
            reading, message=f"invoice totals 2025, also {name}", listing=listing, scope=scope
        )

        expected = (
            [KnowledgeDocumentCriteria(path_glob=f"**/{name}"), *widened] if widened else [KnowledgeDocumentCriteria()]
        )
        assert request.selection == KnowledgeDocumentSelection(any_of=expected, path_date_range=YEAR_2025)

    @pytest.mark.asyncio
    async def test_a_year_folder_typed_in_an_earlier_turn_stays_in_a_follow_up(self):
        """Review suggestion 1: "the same, only Q1" is a first reading too; the folder the user typed before stays."""
        earlier = (
            ChatMessage(role=MessageRole.USER, content="invoice totals 2025 from invoices/2025"),
            ChatMessage(role=MessageRole.ASSISTANT, content="Here are the invoice totals."),
        )
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)

        request, _, _ = await _discover(_dated_reading(location), message="the same, only for 2025", earlier=earlier)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_a_location_the_dialog_keeps_is_not_brought_back_by_the_second_reading(self):
        """Review suggestion 8: a written Filter Condition is read again over the whole conversation, and the model
        wrote the year folder of the first message once more; the Location the dialog kept is the widened one."""
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
        answer = _dialog(rows={"type": "other", "text": "only hardware lines"})

        request, ask, _ = await _discover(
            _dated_reading(location), message="invoice totals 2025", answer=answer, reread=_dated_reading(location)
        )

        assert ask.await_count == 2
        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria(path_glob="invoices/**")], path_date_range=YEAR_2025
        )

    @pytest.mark.asyncio
    async def test_a_file_written_into_another_dialog_part_is_read_alone(self):
        """Round-2 review S1: keeping the dialog's Location over the second reading read the whole scope instead."""
        named = "invoices/acme/credit_note_2025.pdf"
        listing = _listing("invoices/2025/b.pdf", "invoices/acme/g.pdf", named)
        answer = _dialog(documents={"type": "other", "text": "only credit_note_2025.pdf"})
        reread = _reading(RequestedLocation(collection=None, path_glob="**/credit_note_2025.pdf", path_regex=None))

        request, ask, _ = await _discover(_reading(), answer=answer, reread=reread, listing=listing)

        assert ask.await_count == 2
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="**/credit_note_2025.pdf")]

    @pytest.mark.asyncio
    async def test_a_folder_written_as_a_path_into_another_dialog_part_is_read(self):
        location = RequestedLocation(collection=None, path_glob="invoices/**", path_regex=None)
        listing = _listing("invoices/2025/b.pdf", "archive/2024/x.pdf")
        scope = _scope().model_copy(update={"restricting_glob": None})
        answer = _dialog(documents={"type": "other", "text": "only archive/2024"})
        reread = _reading(RequestedLocation(collection=None, path_glob="archive/2024/**", path_regex=None))

        request, _, _ = await _discover(_reading(location), answer=answer, reread=reread, listing=listing, scope=scope)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="archive/2024/**")]

    @pytest.mark.asyncio
    async def test_a_location_the_dialog_drops_stays_dropped_and_a_typed_reply_keeps_the_second_reading(self):
        location = RequestedLocation(collection=None, path_glob="invoices/2024/**", path_regex=None)
        dropped = _dialog(where={"type": "option", "option_index": 1}, rows={"type": "other", "text": "only hardware"})

        dropped_request, _, _ = await _discover(_reading(location), answer=dropped, reread=_reading(location))
        typed_request, _, _ = await _discover(_reading(), answer="also the 2024 invoices", reread=_reading(location))

        assert dropped_request.selection.any_of == [KnowledgeDocumentCriteria()]
        assert typed_request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2024/**")]

    @pytest.mark.asyncio
    async def test_a_year_folder_the_user_types_into_the_form_is_read_as_typed(self):
        """The answer names the folder in words, so only reading it as the user's own keeps the folder."""
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
        answer = _dialog(where={"type": "other", "text": "only the 2025 folder under invoices"})

        request, ask, _ = await _discover(_dated_reading(), answer=answer, reread=_dated_reading(location))

        assert ask.await_count == 2
        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria(path_glob="invoices/2025/**")], path_date_range=YEAR_2025
        )

    @pytest.mark.asyncio
    async def test_several_named_places_select_any_of_them(self):
        locations = [
            RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None),
            RequestedLocation(collection=None, path_glob=None, path_regex="2024"),
        ]

        request, _, _ = await _discover(_reading(*locations))

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**"),
            KnowledgeDocumentCriteria(path_regex="2024"),
        ]

    @pytest.mark.asyncio
    async def test_a_named_place_without_documents_answers_with_the_scopes_folders(self):
        location = RequestedLocation(collection=None, path_glob="invoices/2026/**", path_regex=None)

        answer, _, _ = await _discover(_reading(location))

        assert isinstance(answer, CompleteConversationEvent)
        text = answer.stop.output_messages[-1].content
        assert text.startswith("No document in this agent's scope is at `invoices/2026/**`, so nothing was extracted.")
        assert "**By folder:** invoices/2024/q1 (1), invoices/2024/q2 (1), invoices/2025/q1 (1)" in text

    @pytest.mark.asyncio
    async def test_a_file_path_the_model_read_as_a_topic_is_still_where_the_rows_come_from(self):
        message = "List the requirements in invoices/2025/q1/c.pdf. Columns: id, requirement."

        request, _, _ = await _discover(_reading(), message=message)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="**/invoices/2025/q1/c.pdf")]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("message", "folder", "glob"),
        [
            (f"Line items of {FOLDER}/{NAMED}?", FOLDER, f"**/{FOLDER}/{NAMED}"),
            (f"Line items of {NAMED}?", FOLDER, f"**/{NAMED}"),
            ("Line items of zugferd_2p0_EXTENDED_Warenrechnung, please.", FOLDER, f"**/{NAMED}"),
            ("Line items of ZUGFERD_2p0_extended_warenrechnung.PDF", FOLDER, f"**/{NAMED}"),
            ("Line items of acme invoice 42.pdf.", "invoices/acme", "**/acme invoice 42.pdf"),
        ],
        ids=["full-path", "name", "name-without-extension", "other-case", "name-with-spaces"],
    )
    async def test_a_named_file_wins_over_the_folder_the_reading_made_of_it(self, message: str, folder: str, glob: str):
        """Real invoices: Kimi read `einvoices/zugferd/x.pdf` as `einvoices/zugferd/**` and 81 rows came back for 6."""
        reading = _reading(RequestedLocation(collection=None, path_glob=f"{folder}/**", path_regex=None))

        request, _, _ = await _discover(reading, message=message, listing=_listing(*NAMED_FILES))

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob=glob)]

    @pytest.mark.asyncio
    async def test_another_place_the_user_named_next_to_the_file_is_kept(self):
        reading = _reading(
            RequestedLocation(collection=None, path_glob=f"{FOLDER}/**", path_regex=None),
            RequestedLocation(collection=None, path_glob="invoices/acme/**", path_regex=None),
        )

        request, _, _ = await _discover(reading, message=f"{NAMED} and the acme folder", listing=_listing(*NAMED_FILES))

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob=f"**/{NAMED}"),
            KnowledgeDocumentCriteria(path_glob="invoices/acme/**"),
        ]

    @pytest.mark.asyncio
    async def test_a_reading_of_the_exact_file_is_not_doubled(self):
        reading = _reading(RequestedLocation(collection=None, path_glob=f"**/{NAMED}", path_regex=None))

        request, _, _ = await _discover(reading, message=f"Items of {NAMED}", listing=_listing(*NAMED_FILES))

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob=f"**/{NAMED}")]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "message",
        ["List all Rechnung totals.", "Items of unknown_2024.pdf"],
        ids=["plain-word-stem", "name-of-no-document"],
    )
    async def test_a_word_that_names_no_file_in_scope_leaves_the_whole_scope(self, message: str):
        request, _, _ = await _discover(_reading(), message=message, listing=_listing(*NAMED_FILES))

        assert request.selection.any_of == [KnowledgeDocumentCriteria()]

    @pytest.mark.asyncio
    async def test_a_name_shared_by_two_folders_reads_both_files(self):
        listing = _listing("invoices/a/x-1.pdf", "invoices/b/x-1.pdf", "invoices/b/y.pdf")

        request, _, _ = await _discover(_reading(), message="Rows of x-1.pdf", listing=listing)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="**/x-1.pdf")]
        assert len(listing.matching_glob("**/x-1.pdf").documents) == 2

    @pytest.mark.asyncio
    async def test_the_last_folders_of_a_path_find_the_document_they_end(self):
        request, _, _ = await _discover(_reading(), message="Requirements in /q1/c.pdf, please.")

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="**/q1/c.pdf")]

    @pytest.mark.asyncio
    async def test_a_written_file_path_outside_the_scope_is_reported_not_replaced_by_one_of_the_same_name(self):
        message = "List the requirements in alpha/2025/q1/c.pdf. Columns: id, requirement."

        answer, _, _ = await _discover(_reading(), message=message)

        assert isinstance(answer, CompleteConversationEvent)
        assert "is at `**/alpha/2025/q1/c.pdf`" in answer.stop.output_messages[-1].content

    @pytest.mark.asyncio
    async def test_a_place_outside_the_profiles_glob_holds_nothing(self):
        location = RequestedLocation(collection=None, path_glob="other/**", path_regex=None)

        answer, _, _ = await _discover(_reading(location))

        assert isinstance(answer, CompleteConversationEvent)
        assert "is at `other/**`" in answer.stop.output_messages[-1].content
        assert "other/2026" not in answer.stop.output_messages[-1].content

    @pytest.mark.asyncio
    async def test_an_invalid_path_pattern_is_left_to_the_extraction_to_report(self):
        location = RequestedLocation(collection=None, path_glob=None, path_regex="(unclosed")

        request, _, _ = await _discover(_reading(location))

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_regex="(unclosed")]

    @pytest.mark.asyncio
    async def test_a_message_that_asks_for_no_table_is_told_what_the_agent_does(self):
        answer, _, _ = await _discover(_reading(is_table_request=False))

        assert isinstance(answer, CompleteConversationEvent)
        assert answer.stop.output_messages[-1].content == T(
            "agent.knowledge_extraction_agent.messages.not_a_table_request"
        )

    @pytest.mark.asyncio
    async def test_a_model_that_read_no_usable_request_asks_for_one(self):
        answer, _, _ = await _discover(None)

        assert isinstance(answer, CompleteConversationEvent)
        assert answer.stop.output_messages[-1].content == T("agent.knowledge_extraction_agent.messages.no_request")

    @pytest.mark.asyncio
    async def test_a_yes_while_a_sample_awaits_confirms_it(self):
        thread = _Thread()
        await _awaiting(thread)

        request, ask, _ = await _discover(_reading(confirms_sample=True), thread=thread)

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.confirmed, request.selection, request.collections) == (True, None, [FINANCE])
        assert ask.await_args.args[4] is True

    @pytest.mark.asyncio
    async def test_a_confirmation_without_a_sample_is_read_as_a_new_request(self):
        request, _, _ = await _discover(_reading(confirms_sample=True))

        assert isinstance(request, ExtractRecordsEvent)
        assert request.confirmed is False
        assert request.selection is not None


RECEIPTS = BucketNamespacePair(bucket_name="uatinvoices", namespace_name="receipts")
INVOICE = BucketNamespacePair(bucket_name="uatinvoices", namespace_name="invoice")
RECEIPTS_FIELDS = {"collection": RECEIPTS, "collection_name": "uatinvoices/receipts"}
INVOICE_FIELDS = {"collection": INVOICE, "collection_name": "uatinvoices/invoice"}


def _two_collections() -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[
            KnowledgeDocumentCollection(identifier="uatinvoices/receipts", collection=RECEIPTS, label="Receipts"),
            KnowledgeDocumentCollection(identifier="uatinvoices/invoice", collection=INVOICE, label="Invoices"),
        ]
    )


def _at_root() -> KnowledgeDocumentListing:
    documents = [
        _document("20181024_018.pdf").model_copy(update={"id": "r1", **RECEIPTS_FIELDS}),
        _document("2019/20190102_001.pdf").model_copy(update={"id": "r2", **RECEIPTS_FIELDS}),
        _document("20181024_018.pdf").model_copy(update={"id": "i1", **INVOICE_FIELDS}),
    ]
    return KnowledgeDocumentListing.from_summaries(documents)


async def _from_collections(location: RequestedLocation, answer: str | None = AS_UNDERSTOOD) -> Any:
    step, _, _ = await _discover(_reading(location), scope=_two_collections(), listing=_at_root(), answer=answer)
    return step


class TestCollectionAsLocation:
    @pytest.mark.asyncio
    async def test_a_named_collection_selects_only_its_documents(self):
        receipts = RequestedLocation(collection="uatinvoices/receipts", path_glob=None, path_regex=None)

        request = await _from_collections(receipts)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection.any_of == [KnowledgeDocumentCriteria(collection="uatinvoices/receipts")]

    @pytest.mark.asyncio
    async def test_a_collection_with_a_folder_selects_that_folder_of_that_collection(self):
        receipts_2019 = RequestedLocation(collection="uatinvoices/receipts", path_glob="2019/**", path_regex=None)

        request = await _from_collections(receipts_2019)

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(collection="uatinvoices/receipts", path_glob="2019/**")
        ]

    @pytest.mark.asyncio
    async def test_the_form_shows_the_collection_and_lists_the_collections_to_name(self):
        receipts = RequestedLocation(collection="uatinvoices/receipts", path_glob=None, path_regex=None)

        form = await _from_collections(receipts, answer=None)

        where = form.questions[0]
        assert where.options[0].description == "uatinvoices/receipts"
        assert "Collections: uatinvoices/receipts (2), uatinvoices/invoice (1)" in where.question
        assert "No document" not in form.question

    @pytest.mark.asyncio
    async def test_a_collection_written_into_the_path_is_flagged_in_the_form_before_it_is_confirmed(self):
        prefixed = RequestedLocation(collection=None, path_glob="uatinvoices/receipts/**", path_regex=None)

        form = await _from_collections(prefixed, answer=None)

        notice = (
            "No document in this agent's scope is at `uatinvoices/receipts/**`. Name another collection, folder or "
            "file, or choose all documents."
        )
        assert form.question.startswith(notice)
        assert form.questions[0].question.startswith(notice)

    @pytest.mark.asyncio
    async def test_a_collection_outside_the_scope_holds_nothing(self):
        other = RequestedLocation(collection="legal/contracts", path_glob=None, path_regex=None)

        answer = await _from_collections(other)

        assert isinstance(answer, CompleteConversationEvent)
        assert "No document in this agent's scope is at `legal/contracts`" in answer.stop.output_messages[-1].content

    @pytest.mark.asyncio
    async def test_only_the_understood_places_that_hold_nothing_are_flagged_in_the_form(self):
        receipts = RequestedLocation(collection="uatinvoices/receipts", path_glob=None, path_regex=None)
        prefixed = RequestedLocation(collection=None, path_glob="uatinvoices/invoice/**", path_regex=None)

        form, _, _ = await _discover(
            _reading(receipts, prefixed), scope=_two_collections(), listing=_at_root(), answer=None
        )

        assert form.question.startswith("No document in this agent's scope is at `uatinvoices/invoice/**`.")
        assert "`uatinvoices/receipts`" not in form.question.split("\n")[0]

    def test_the_message_names_collections_as_the_scope_does(self):
        lines = SelectionFacets.lines(_at_root().documents, T)

        assert "**By collection:** uatinvoices/receipts (2), uatinvoices/invoice (1)" in lines


def _dialog(**answers: dict[str, Any]) -> str:
    return json.dumps({"where": {"type": "option", "option_index": 0}, **answers})


class TestRequestForm:
    @pytest.mark.asyncio
    async def test_the_request_is_asked_back_as_four_questions_and_as_text(self):
        form, ask, _ = await _discover(_reading(), answer=None)

        assert isinstance(form, ExtractionRequestFormRequestEvent)
        assert form.hitl_type == "chat"
        assert form.topic.event_name == "ExtractionRequestFormResponseEvent"
        where, documents, rows, columns = form.questions
        assert [option.label for option in where.options] == ["All documents"]
        assert [option.label for option in documents.options] == ["Every document"]
        assert [option.label for option in rows.options] == ["As understood", "Every row"]
        assert rows.options[0].description == "only Hooli hardware"
        assert [(option.label, option.description) for option in columns.options] == [("As understood", "item, amount")]
        assert all(question.allow_other for question in form.questions)
        assert [question.header for question in form.questions] == [
            "Location",
            "Document Condition",
            "Filter Condition",
            "Values to extract",
        ]
        assert where.question == (
            "Which documents should I read? I understood: all documents in scope. To read only some, name a "
            "collection, a folder or a file; a period goes under Document Condition. Folders: invoices/2024/q1 (1), "
            "invoices/2024/q2 (1), invoices/2025/q1 (1)"
        )
        assert documents.question.startswith("Which documents count? I understood: every document at the location.")
        assert rows.question.endswith(
            "A condition on each record, not on the whole document and not a calculation, e.g. only hardware items · "
            "amounts above CHF 1,000 · lines from Lieferant GmbH on a statement."
        )
        assert "→ one row per invoice; item, quantity, net amount → one row per line item." in columns.question
        assert "- **Filter Condition:** only Hooli hardware" in form.question
        reply, location, document, condition, values = form.question.split("\n")[-5:]
        assert reply == "Reply *yes* to go ahead, or write what to change:"
        assert location == f"- **Location:** {where.question.split('scope. ')[1]}"
        assert document.startswith("- **Document Condition:** A condition the whole document must meet")
        assert condition.endswith(rows.question.split("Hooli hardware. ")[1])
        assert values.startswith("- **Values to extract:** The values decide what a row is")
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_long_folder_list_is_cut_at_the_end_of_the_question(self):
        folders = [f"invoices/supplier-with-a-long-name-{index:02d}/x.pdf" for index in range(12)]

        form, _, _ = await _discover(
            _reading(calculation="the sum of all invoices"), answer=None, listing=_listing(*folders)
        )

        where = form.questions[0].question
        assert len(where) == 500
        assert where.startswith("I don't calculate the sum of all invoices.")
        assert "Folders: invoices/supplier-with-a-long-name-" in where
        assert where.endswith("…")

    @pytest.mark.asyncio
    async def test_a_named_place_can_be_kept_or_dropped(self):
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)

        form, _, _ = await _discover(_reading(location), answer=None)

        assert [(option.label, option.description) for option in form.questions[0].options] == [
            ("As understood", "invoices/2025/**"),
            ("All documents", "Read every document in this agent's scope"),
        ]

    @pytest.mark.asyncio
    async def test_as_understood_extracts_the_reading_without_reading_again(self):
        request, ask, _ = await _discover(_reading())

        assert isinstance(request, ExtractRecordsEvent)
        assert request.instructions == "only Hooli hardware"
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_the_second_options_drop_the_place_and_the_row_condition(self):
        location = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
        answer = json.dumps(
            {"where": {"type": "option", "option_index": 1}, "rows": {"type": "option", "option_index": 1}}
        )

        request, ask, _ = await _discover(_reading(location), answer=answer)

        assert request.selection == KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()])
        assert request.instructions is None
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_written_answer_is_read_once_more_with_the_form_before_it(self):
        reread = _reading().model_copy(update={"instructions": "only invoices dated June 2018"})
        answer = _dialog(rows={"type": "other", "text": "only invoices dated June 2018"})

        request, ask, _ = await _discover(_reading(), answer=answer, reread=reread)

        assert request.instructions == "only invoices dated June 2018"
        history = ask.await_args_list[1].args[0]
        assert history[-2].role == MessageRole.ASSISTANT
        assert "- **Filter Condition:** only Hooli hardware" in history[-2].content
        assert history[-1].content.splitlines() == [
            "**Location:** all documents in scope",
            "**Document Condition:** every document at the location",
            "**Filter Condition:** only invoices dated June 2018",
            "**Values to extract:** item, amount",
        ]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("reply", ["yes", "Ja!", " ok. "])
    async def test_a_typed_yes_keeps_the_reading(self, reply: str):
        request, ask, _ = await _discover(_reading(), answer=reply)

        assert request.instructions == "only Hooli hardware"
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_typed_correction_is_read_once_more(self):
        reread = _reading().model_copy(update={"fields": "item, amount, date"})

        request, ask, _ = await _discover(_reading(), answer="add the date column", reread=reread)

        assert request.fields == "item, amount, date"
        assert ask.await_args_list[1].args[0][-1].content == "add the date column"

    @pytest.mark.asyncio
    async def test_a_calculation_is_named_first_in_the_form_and_under_the_table(self):
        notice = T("agent.knowledge_extraction_agent.form.calculation_notice", calculation="the sum of all invoices")
        reading = _reading(calculation="the sum of all invoices")

        form, _, _ = await _discover(reading, answer=None)
        request, ask, _ = await _discover(reading)

        assert notice.startswith("I don't calculate the sum of all invoices.")
        assert form.question.startswith(f"{notice}\n")
        assert form.questions[0].question.startswith(f"{notice} Which documents should I read?")
        assert not form.questions[1].question.startswith(notice)
        assert request.notices[0] == notice
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_without_a_calculation_neither_the_form_nor_the_table_names_one(self):
        form, _, _ = await _discover(_reading(), answer=None)
        request, _, _ = await _discover(_reading())

        assert form.question.startswith("Before I read the documents")
        assert form.questions[0].question.startswith("Which documents should I read?")
        assert not any("calculate" in notice for notice in request.notices)

    @pytest.mark.asyncio
    async def test_with_discovery_the_form_also_asks_the_exact_and_the_semantic_keywords(self):
        reading = _reading(document_kind="supplier invoice with line items")

        form, _, _ = await _discover(reading, discovery=True, answer=None)

        assert [question.header for question in form.questions] == [
            "Location",
            "Document Condition",
            "Filter Condition",
            "Values to extract",
            "Exact keyword(s)",
            "Semantic keyword(s)",
        ]
        exact, semantic = form.questions[4:]
        assert [(option.label, option.description) for option in exact.options] == [
            ("As understood", "Hooli"),
            ("None", "Let the search decide"),
        ]
        assert semantic.options[0].description == "supplier invoice with line items"
        assert "Lieferant GmbH" in exact.question
        assert "- **Semantic keyword(s):** supplier invoice with line items" in form.question

    @pytest.mark.asyncio
    async def test_keywords_the_request_did_not_name_offer_none_first(self):
        reading = _reading().model_copy(update={"document_terms": None})

        form, _, _ = await _discover(reading, discovery=True, answer=None)

        assert [option.label for option in form.questions[4].options] == ["None"]
        assert [option.label for option in form.questions[5].options] == ["None"]

    @pytest.mark.asyncio
    async def test_without_discovery_the_form_asks_four_parts(self):
        form, _, _ = await _discover(_reading(document_kind="supplier invoice"), answer=None)

        assert len(form.questions) == 4

    @pytest.mark.asyncio
    async def test_a_named_document_condition_can_be_kept_or_dropped(self):
        form, _, _ = await _discover(_reading(document_condition="from Hooli"), answer=None)

        documents = form.questions[1]
        assert [(option.label, option.description) for option in documents.options] == [
            ("As understood", "from Hooli"),
            ("Every document", "Read every document at the location"),
        ]
        assert "- **Document Condition:** from Hooli" in form.question

    @pytest.mark.asyncio
    async def test_a_written_document_condition_is_read_again(self):
        reread = _reading(document_condition="only signed versions")
        answer = _dialog(documents={"type": "other", "text": "only signed versions"})

        request, ask, _ = await _discover(_reading(document_condition="from Hooli"), answer=answer, reread=reread)

        assert request.document_condition == "only signed versions"
        assert "**Document Condition:** only signed versions" in ask.await_args_list[1].args[0][-1].content.splitlines()

    @pytest.mark.asyncio
    async def test_dropping_the_document_condition_extracts_every_document(self):
        answer = _dialog(documents={"type": "option", "option_index": 1})

        request, ask, _ = await _discover(_reading(document_condition="from Hooli"), answer=answer)

        assert request.document_condition is None
        assert request.instructions == "only Hooli hardware"
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("dropped", "written", "cleared"),
        [
            ("where", "rows", {"selection": KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()])}),
            ("documents", "rows", {"document_condition": None}),
            ("rows", "columns", {"instructions": None}),
        ],
    )
    async def test_a_part_dropped_next_to_a_written_one_stays_dropped_after_the_second_reading(
        self, dropped: str, written: str, cleared: dict[str, Any]
    ):
        """The second reading sees the first message too and may bring the dropped part back (e2e S8c)."""
        place = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
        understood = _reading(place, document_condition="from Hooli")
        answer = json.dumps(
            {dropped: {"type": "option", "option_index": 1}, written: {"type": "other", "text": "only hardware lines"}}
        )

        request, ask, _ = await _discover(understood, answer=answer, reread=understood)

        assert ask.await_count == 2
        assert {field: getattr(request, field) for field in cleared} == cleared

    @pytest.mark.asyncio
    async def test_the_form_shows_the_period_under_document_condition(self):
        form, _, _ = await _discover(_dated_reading(document_condition="from Hooli"), answer=None)
        period_only, _, _ = await _discover(_dated_reading(), answer=None)

        assert form.questions[1].options[0].description == f"from Hooli; {PERIOD_WORDS}"
        assert f"- **Document Condition:** from Hooli; {PERIOD_WORDS}" in form.question
        assert period_only.questions[1].options[0].description == PERIOD_WORDS

    @pytest.mark.asyncio
    async def test_dropping_the_document_condition_drops_the_period(self):
        answer = _dialog(documents={"type": "option", "option_index": 1})

        request, _, _ = await _discover(_dated_reading(document_condition="from Hooli"), answer=answer)

        assert request.document_condition is None
        assert request.selection.path_date_range is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "typed",
        [
            "Document Condition: Every document",
            "document condition: every document at the location.",
            "- **Document Condition:** Every document\nFilter Condition: only hardware lines",
        ],
    )
    async def test_typing_every_document_drops_the_period_even_when_the_second_reading_keeps_it(self, typed: str):
        """A typed correction is read again, and the model kept the period from the first message (e2e F2)."""
        kept_by_the_model = _dated_reading(document_condition="from Hooli")

        request, ask, _ = await _discover(_dated_reading(), answer=typed, reread=kept_by_the_model)

        assert ask.await_count == 2
        assert request.document_condition is None
        assert request.selection.path_date_range is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("typed", "kept"),
        [
            ("Document Condition: dated 2024", "dated 2024"),
            ("Document Condition: Every document from Hooli", "Every document from Hooli"),
            ("Every document", None),
        ],
    )
    async def test_a_typed_document_condition_that_is_not_the_drop_option_keeps_the_second_reading(
        self, typed: str, kept: str | None
    ):
        reread = _dated_reading(document_condition=kept)

        request, ask, _ = await _discover(_dated_reading(), answer=typed, reread=reread)

        assert ask.await_count == 2
        assert request.document_condition == kept
        assert request.selection.path_date_range is not None

    @pytest.mark.asyncio
    async def test_the_form_pasted_back_unchanged_drops_no_part_the_request_did_not_name(self):
        """The unnamed parts read "all documents in scope", "every document at the location" and "every row", the
        texts that drop a named part; pasted back with a period and more written below, they must not clear what the
        second reading takes from it (round-3 review S1)."""
        understood = _reading().model_copy(update={"instructions": None})
        form, _, _ = await _discover(understood, answer=None)
        place = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
        reread = _reading(place, period_start="2024-01-01", period_end="2024-12-31")
        reply = f"{form.question}\n\nonly 2024, from invoices/2025, only Hooli hardware"

        request, ask, _ = await _discover(understood, answer=reply, reread=reread)

        assert "- **Document Condition:** every document at the location" in form.question
        assert ask.await_count == 2
        assert request.selection.path_date_range == PathDateRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
        assert request.selection.any_of == [place.as_criteria()]
        assert request.instructions == "only Hooli hardware"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "answer",
        [
            "Document Condition: Every document\nLocation: 2024",
            _dialog(documents={"type": "option", "option_index": 1}, where={"type": "other", "text": "2024"}),
        ],
    )
    async def test_dropping_the_document_condition_keeps_a_new_period_written_elsewhere(self, answer: str):
        """Only the period understood before is cleared again; one the second reading took from another part stays."""
        reread = _reading(document_condition="from Hooli", period_start="2024-01-01", period_end="2024-12-31")

        request, ask, _ = await _discover(_dated_reading(document_condition="from Hooli"), answer=answer, reread=reread)

        assert ask.await_count == 2
        assert request.document_condition is None
        assert request.selection.path_date_range == PathDateRange(start=date(2024, 1, 1), end=date(2024, 12, 31))

    @pytest.mark.parametrize("locale", LOCALES)
    @pytest.mark.parametrize("key", ["where", "documents", "rows"])
    @pytest.mark.parametrize("label", ["anything", "everything"])
    def test_a_typed_drop_line_as_the_form_writes_it_drops_that_part_alone(self, locale: str, key: str, label: str):
        t = AgentLocaleHandler(locale)
        reply = f"- {ExtractionForm.line(key, t(f'{FORM}.{key}.{label}'), t)}"
        dropped = [part for part in ("where", "documents", "rows") if ExtractionForm.typed_dropped(reply, part, t)]

        assert dropped == [key]

    @pytest.mark.parametrize(
        ("locale", "reply", "key"),
        [
            ("en", "filter condition: every row.", "rows"),
            ("de", "Dokumentbedingung: jedes Dokument", "documents"),
            ("de", "Ablageort: Alle Dokumente", "where"),
            ("fr", "- **Condition sur le document\u00a0:** Chaque document", "documents"),
            ("fr", "Emplacement: tous les documents du périmètre", "where"),
            ("it", "Condizione sul documento: Ogni documento", "documents"),
            ("it", "Condizione di filtro: ogni riga", "rows"),
        ],
    )
    def test_a_typed_drop_line_is_recognised_in_the_runs_locale(self, locale: str, reply: str, key: str):
        assert ExtractionForm.typed_dropped(reply, key, AgentLocaleHandler(locale))

    @pytest.mark.parametrize(
        ("locale", "reply"),
        [
            ("de", "Document Condition: Every document"),
            ("fr", "Condition sur le document : chaque document de l\u2019emplacement"),
        ],
    )
    def test_a_drop_line_in_another_locale_or_spelling_is_left_to_the_model(self, locale: str, reply: str):
        """A header of another locale, or a typographic apostrophe, is not matched: the second reading reads it."""
        assert not ExtractionForm.typed_dropped(reply, "documents", AgentLocaleHandler(locale))

    @pytest.mark.asyncio
    async def test_a_period_written_into_document_condition_is_read_again(self):
        reread = _reading(document_condition="from Hooli", period_start="2024-01-01", period_end="2024-12-31")
        answer = _dialog(documents={"type": "other", "text": "from Hooli, dated 2024"})

        request, ask, _ = await _discover(_dated_reading(document_condition="from Hooli"), answer=answer, reread=reread)

        assert ask.await_count == 2
        assert request.selection.path_date_range == PathDateRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
        assert request.document_condition == "from Hooli"

    def test_the_lines_without_a_condition_name_every_document_at_the_location(self):
        """A correction of the rows alone sends these lines, so the second reading keeps the condition null."""
        lines = ExtractionRequestParts.of(_reading(), T).lines(T)

        assert "**Document Condition:** every document at the location" in lines

    @pytest.mark.asyncio
    async def test_none_on_both_keywords_lets_the_search_decide(self):
        answer = _dialog(
            rows={"type": "option", "option_index": 0},
            columns={"type": "option", "option_index": 0},
            exact={"type": "option", "option_index": 1},
            semantic={"type": "option", "option_index": 1},
        )

        loop, ask, _ = await _discover(_reading(document_kind="invoice"), discovery=True, answer=answer)

        assert loop.mode == ToolLoopMode.GATHER
        assert loop.history[-1].content.splitlines()[-2:] == [
            "**Exact keyword(s):** none",
            "**Semantic keyword(s):** none",
        ]
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_written_keywords_reach_the_search_as_written(self):
        answer = _dialog(
            exact={"type": "other", "text": "Lieferant GmbH"},
            semantic={"type": "other", "text": "supplier invoice"},
        )

        loop, _, _ = await _discover(_reading(), discovery=True, answer=answer)

        assert "**Exact keyword(s):** Lieferant GmbH" in loop.history[-1].content
        assert "**Semantic keyword(s):** supplier invoice" in loop.history[-1].content

    @pytest.mark.asyncio
    async def test_a_correction_the_model_cannot_read_asks_for_a_request(self):
        answer, _, _ = await _discover(_reading(), answer="hmm", reread=None)

        assert isinstance(answer, CompleteConversationEvent)
        assert answer.stop.output_messages[-1].content == T("agent.knowledge_extraction_agent.messages.no_request")


class TestDiscovery:
    @pytest.mark.asyncio
    async def test_with_discovery_a_yes_while_a_sample_awaits_still_confirms_it(self):
        thread = _Thread()
        await _awaiting(thread)

        request, ask, _ = await _discover(_reading(confirms_sample=True), discovery=True, thread=thread)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.confirmed is True
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_with_discovery_a_new_request_while_a_sample_awaits_runs_the_loop(self):
        thread = _Thread()
        await _awaiting(thread)

        loop, ask, _ = await _discover(_reading(), discovery=True, thread=thread)

        assert loop.mode == ToolLoopMode.GATHER
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_with_discovery_an_unreadable_message_while_a_sample_awaits_asks_for_a_request(self):
        thread = _Thread()
        await _awaiting(thread)

        answer, _, _ = await _discover(None, discovery=True, thread=thread)

        assert isinstance(answer, CompleteConversationEvent)
        assert answer.stop.output_messages[-1].content == T("agent.knowledge_extraction_agent.messages.no_request")


class TestRequestReading:
    @staticmethod
    def _llm_config(predict: AsyncMock) -> MagicMock:
        llm = MagicMock()
        llm.model_copy.return_value.astructured_predict = predict
        llm_config = MagicMock()
        llm_config.cost_reporting_llm.return_value.__aenter__ = AsyncMock(return_value=llm)
        llm_config.cost_reporting_llm.return_value.__aexit__ = AsyncMock(return_value=None)
        return llm_config

    @pytest.mark.asyncio
    async def test_the_request_is_read_deterministically_with_the_conversation_before_it(self):
        predict = AsyncMock(return_value=_reading())
        llm_config = self._llm_config(predict)
        history = [
            ChatMessage(role=MessageRole.SYSTEM, content="Instructions."),
            ChatMessage(role=MessageRole.USER, content="Hardware on the 2025 invoices"),
            ChatMessage(role=MessageRole.ASSISTANT, content="Here is the sample."),
            ChatMessage(role=MessageRole.USER, content="yes"),
        ]

        reading = await ExtractionRequestReading.ask(
            history, _scope(), ["**By folder:** a (1)"], "Profile rule.", True, llm_config, _displayer(), None, T
        )

        assert reading == _reading()
        llm = llm_config.cost_reporting_llm.return_value.__aenter__.return_value
        assert llm.model_copy.call_args.kwargs["update"]["temperature"] == 0.0
        kwargs = predict.await_args.kwargs
        assert kwargs["request"] == "yes"
        assert kwargs["awaiting_sample"] is True
        assert kwargs["profile_instructions"] == "Profile rule."
        assert kwargs["facets"] == "**By folder:** a (1)"
        assert kwargs["conversation"] == "user: Hardware on the 2025 invoices\n\nassistant: Here is the sample."
        assert kwargs["today"] == date.today().isoformat()

    @pytest.mark.asyncio
    async def test_an_unusable_answer_is_none(self):
        llm_config = self._llm_config(AsyncMock(side_effect=ValueError("unterminated JSON")))

        reading = await ExtractionRequestReading.ask(
            [ChatMessage(role=MessageRole.USER, content="x")],
            _scope(),
            [],
            None,
            False,
            llm_config,
            _displayer(),
            None,
            T,
        )

        assert reading is None

    @pytest.mark.asyncio
    async def test_an_answer_cut_off_in_its_term_list_is_read_again_without_the_terms(self):
        plain = ExtractionRequestPlainAnswer(
            is_table_request=True,
            confirms_sample=False,
            locations=[],
            fields="item, amount",
            instructions="hardware",
            calculation=None,
            document_kind=None,
        )
        predict = AsyncMock(side_effect=[ValueError("EOF while parsing 'Drain|Sewer|Pipe|Tube|H"), plain])

        reading = await ExtractionRequestReading.ask(
            [ChatMessage(role=MessageRole.USER, content="Hardware lines")],
            _scope(),
            [],
            None,
            False,
            self._llm_config(predict),
            _displayer(),
            None,
            T,
        )

        assert [call.args[0] for call in predict.await_args_list] == [
            ExtractionRequestAnswer,
            ExtractionRequestPlainAnswer,
        ]
        assert reading == ExtractionRequestAnswer(
            is_table_request=True,
            confirms_sample=False,
            locations=[],
            fields="item, amount",
            instructions="hardware",
            calculation=None,
            document_kind=None,
            row_terms=None,
            document_terms=None,
        )

    @pytest.mark.parametrize(
        ("locale", "example"),
        [
            (
                "en",
                'Filter Condition: "sum all the items in the invoice", goes into calculation, never into '
                "document_condition, instructions",
            ),
            (
                "de",
                'Filterbedingung: "summiere alle Positionen der Rechnung", gehört in calculation, nie in '
                "document_condition, instructions",
            ),
            (
                "fr",
                'Condition de filtre : "additionne toutes les positions de la facture", va dans calculation, jamais',
            ),
            (
                "it",
                'Condizione di filtro: "somma tutte le voci della fattura", va in calculation, mai in '
                "document_condition, instructions",
            ),
        ],
    )
    def test_a_calculation_written_into_the_form_is_read_as_a_calculation_not_a_condition(
        self, locale: str, example: str
    ):
        """Real invoices: "Sum all the items in the invoice" under Which rows became the row condition, and the
        extraction model summed item lines itself on 2 of 106 invoices instead of reading their printed totals."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")

        assert example in prompt

    @pytest.mark.parametrize("locale", LOCALES)
    def test_a_word_from_file_names_is_matched_anywhere_in_them(self, locale: str):
        """Asked for "the Overview xlsx files", it looked for names that start with Overview, and none did."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")

        assert "**/*Overview*.xlsx" in next(line for line in prompt.splitlines() if line.startswith("- locations"))

    @pytest.mark.parametrize(
        ("locale", "amount", "nothing_added"),
        [
            ("en", "before or after discount", "add no meaning the message does not give"),
            ("de", "vor oder nach Rabatt", "ergänze keine Bedeutung, die die Nachricht nicht nennt"),
            ("fr", "avant ou après remise", "n'ajoute aucun sens que le message ne donne pas"),
            ("it", "prima o dopo lo sconto", "non aggiungere un significato che il messaggio non dà"),
        ],
    )
    def test_a_column_keeps_what_the_message_says_about_its_meaning(self, locale: str, amount: str, nothing_added: str):
        """The columns are all the schema is made from, so a definition left out here never reaches a document."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")
        fields = next(line for line in prompt.splitlines() if re.match(r"- fields ?:", line))

        assert amount in fields
        assert nothing_added in fields

    @pytest.mark.parametrize("locale", LOCALES)
    def test_a_period_is_read_into_period_start_and_period_end(self, locale: str):
        """The model writes the period as dates and code puts it into words, never the model into the condition."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")
        fields = ExtractionRequestPlainAnswer.model_fields

        assert all(text in prompt for text in ("2018-10-01", "2018-12-31", "{{ today }}", "period_start", "period_end"))
        assert "dated between 1 October 2018" not in prompt
        assert "'2018-10-01' for Q4 2018" in (fields["period_start"].description or "")
        assert "period_start" in (fields["document_condition"].description or "")

    @pytest.mark.parametrize(
        ("locale", "rows", "example"),
        [
            (
                "en",
                "statement lines, bookings, transactions or time entries",
                '"booking date in February 2025" for "statement lines from February 2025", and period_start and '
                "period_end stay null",
            ),
            (
                "de",
                "Zeilen eines Kontoauszugs, Buchungen, Transaktionen oder Zeiteinträge",
                '"Buchungsdatum im Februar 2025" für "Auszugszeilen vom Februar 2025", und period_start und '
                "period_end bleiben null",
            ),
            (
                "fr",
                "les lignes d'un relevé, les écritures, les transactions ou les saisies de temps",
                "« date d'écriture en février 2025 » pour « lignes de relevé de février 2025 », et period_start et "
                "period_end restent null",
            ),
            (
                "it",
                "le righe di un estratto conto, le registrazioni, le transazioni o le ore registrate",
                '"data di registrazione a febbraio 2025" per "righe dell\'estratto di febbraio 2025", '
                "e period_start e period_end restano null",
            ),
        ],
    )
    def test_a_period_on_dated_rows_filters_the_rows_and_dates_no_document(self, locale: str, rows: str, example: str):
        """A statement's path names its issue date, not its bookings', so a period on its rows matched against the
        paths would leave out a statement holding the wanted rows (round-3 review S2, user decision: row filter only).
        Both bullets name the same rows."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")
        lines = prompt.splitlines()
        period_bullet = next(line for line in lines if line.startswith("- period_start"))
        instructions_bullet = next(line for line in lines if line.startswith("- instructions"))

        assert example in instructions_bullet
        assert rows in instructions_bullet
        assert rows in period_bullet

    @pytest.mark.parametrize(
        ("locale", "examples"),
        [
            (
                "en",
                (
                    '"Document Condition: dated 2024" means',
                    'keeps only "from Hooli"',
                    "A folder path such as invoices/2025 stays the location as written",
                    "from an earlier message",
                ),
            ),
            (
                "de",
                (
                    '"Dokumentbedingung: datiert 2024" bedeutet',
                    'behält nur "von Hooli"',
                    "Ein Ordnerpfad wie invoices/2025 bleibt der Ablageort, wie geschrieben",
                    "früheren Nachricht",
                ),
            ),
            (
                "fr",
                (
                    '"Condition sur le document : datés de 2024"',
                    'ne garde que "de Hooli"',
                    "Un chemin de dossier comme invoices/2025 reste l'emplacement tel qu'écrit",
                    "message précédent",
                ),
            ),
            (
                "it",
                (
                    '"Condizione sul documento: datati 2024"',
                    'tiene solo "di Hooli"',
                    "Un percorso di cartella come invoices/2025 resta la posizione così come è scritto",
                    "messaggio precedente",
                ),
            ),
        ],
    )
    def test_a_period_written_into_the_form_leaves_the_condition_and_every_document_drops_it(
        self, locale: str, examples: tuple[str, ...]
    ):
        """e2e F3: "Document Condition: dated 2024" was kept as the condition next to the period, while a folder path
        stays the location; F2: a typed "every document" kept the period read from the first message."""
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")

        assert all(example in prompt for example in examples)

    @pytest.mark.asyncio
    async def test_a_readable_period_is_normalised_once_at_reading(self):
        predict = AsyncMock(return_value=_reading(period_start="2025", period_end="März 2025"))

        reading = await ExtractionRequestReading.ask(
            [ChatMessage(role=MessageRole.USER, content="x")],
            _scope(),
            [],
            None,
            False,
            self._llm_config(predict),
            _displayer(),
            None,
            T,
        )

        assert reading is not None
        assert (reading.period_start, reading.period_end) == ("2025-01-01", "2025-03-31")

    @pytest.mark.asyncio
    async def test_an_unreadable_period_is_kept_in_the_condition_and_narrows_nothing(self):
        predict = AsyncMock(return_value=_reading(document_condition="from Hooli", period_start="last spring"))

        reading = await ExtractionRequestReading.ask(
            [ChatMessage(role=MessageRole.USER, content="x")],
            _scope(),
            [],
            None,
            False,
            self._llm_config(predict),
            _displayer(),
            None,
            T,
        )

        assert reading is not None
        assert reading.document_condition == "from Hooli; dated on or after last spring"
        assert (reading.period_start, reading.period_end, reading.path_date_range) == (None, None, None)
        assert reading.selection.path_date_range is None

    @pytest.mark.asyncio
    async def test_the_period_is_normalised_after_the_reading_succeeds_not_inside_its_retry(self):
        predict = AsyncMock(side_effect=[_reading(period_start="2025-12-31", period_end="2025-01-01"), _reading()])

        reading = await ExtractionRequestReading.ask(
            [ChatMessage(role=MessageRole.USER, content="x")],
            _scope(),
            [],
            None,
            False,
            self._llm_config(predict),
            _displayer(),
            None,
            T,
        )

        assert predict.await_count == 1
        assert reading is not None
        assert reading.document_condition == "dated between 2025-12-31 and 2025-01-01"

    @pytest.mark.parametrize("locale", LOCALES)
    def test_a_year_is_never_offered_as_a_location(self, locale: str):
        handler = AgentLocaleHandler(locale)
        read_request = handler("agent.record_extraction.prompt.read_request")
        select_now = handler("agent.knowledge_extraction_agent.prompt.select_now")
        locations_bullet = next(line for line in read_request.splitlines() if line.startswith("- locations"))

        assert "2025/**" not in read_request
        assert "2025/**" not in select_now
        assert "period_start" in locations_bullet
        assert "2025" not in (RequestedLocation.model_fields["path_glob"].description or "")
        assert "year" not in (SelectionFallbackCriteria.model_fields["content_query"].description or "")
        assert "year" not in (ExtractionRequestPlainAnswer.model_fields["locations"].description or "")

    def test_a_reading_stored_before_the_period_still_loads(self):
        stored = _reading().model_dump(mode="json")
        del stored["period_start"]
        del stored["period_end"]

        loaded = ExtractionRequestAnswer.model_validate(stored)

        assert (loaded.period_start, loaded.period_end, loaded.path_date_range) == (None, None, None)

    def test_the_plain_fallback_keeps_the_document_condition(self):
        plain = ExtractionRequestPlainAnswer(
            is_table_request=True,
            confirms_sample=False,
            locations=[],
            fields="item, amount",
            document_condition="from Hooli",
            instructions=None,
            calculation=None,
            document_kind=None,
        )

        assert ExtractionRequestAnswer.without_terms(plain).document_condition == "from Hooli"

    def test_a_reading_stored_before_the_document_condition_still_loads(self):
        stored = _reading().model_dump(mode="json")
        del stored["document_condition"]

        assert ExtractionRequestAnswer.model_validate(stored).document_condition is None

    @pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
    def test_the_prompt_names_every_field_of_the_answer(self, locale: str):
        prompt = AgentLocaleHandler(locale)("agent.record_extraction.prompt.read_request")

        fields = ExtractionRequestAnswer.model_json_schema()["properties"]
        assert "calculation" in fields
        assert "profile_condition" not in fields
        for field in fields:
            assert field in prompt
        for field in RequestedLocation.model_fields:
            assert field in prompt


class TestConfirmedLocation:
    """The form shows the files the message names, and what the user confirms there is what is read."""

    @pytest.mark.asyncio
    async def test_the_form_shows_the_named_file_not_the_folder_the_reading_made_of_it(self):
        reading = _reading(RequestedLocation(collection=None, path_glob=f"{FOLDER}/**", path_regex=None))

        form, _, _ = await _discover(
            reading, message=f"Line items of {NAMED}", listing=_listing(*NAMED_FILES), answer=None
        )

        assert form.questions[0].options[0].description == f"**/{NAMED}"

    @pytest.mark.asyncio
    async def test_all_documents_chosen_for_a_named_file_reads_every_document(self):
        reading = _reading(RequestedLocation(collection=None, path_glob=f"{FOLDER}/**", path_regex=None))
        answer = json.dumps({"where": {"type": "option", "option_index": 1}})

        request, _, _ = await _discover(
            reading, message=f"Line items of {NAMED}", listing=_listing(*NAMED_FILES), answer=answer
        )

        assert request.selection == KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()])

    @pytest.mark.asyncio
    async def test_a_location_written_instead_of_the_named_file_is_read_as_written(self):
        reading = _reading(RequestedLocation(collection=None, path_glob=f"{FOLDER}/**", path_regex=None))
        reread = _reading(RequestedLocation(collection=None, path_glob="invoices/acme/**", path_regex=None))
        answer = _dialog(where={"type": "other", "text": "invoices/acme"})

        request, ask, _ = await _discover(
            reading, message=f"Line items of {NAMED}", listing=_listing(*NAMED_FILES), answer=answer, reread=reread
        )

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/acme/**")]
        assert ask.await_count == 2

    @pytest.mark.asyncio
    async def test_a_file_written_into_the_form_wins_over_the_folder_the_second_reading_made_of_it(self):
        reread = _reading(RequestedLocation(collection=None, path_glob=f"{FOLDER}/**", path_regex=None))
        answer = _dialog(where={"type": "other", "text": NAMED})

        request, _, _ = await _discover(_reading(), listing=_listing(*NAMED_FILES), answer=answer, reread=reread)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob=f"**/{NAMED}")]


class TestDeclinedRequest:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("reply", ["no", "Nein.", "abbrechen", " cancel! "])
    async def test_a_typed_no_extracts_nothing_and_says_so(self, reply: str):
        answer, ask, _ = await _discover(_reading(), answer=reply)

        assert isinstance(answer, CompleteConversationEvent)
        assert answer.stop.output_messages[-1].content == T("agent.knowledge_extraction_agent.messages.declined")
        ask.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_typed_no_with_discovery_starts_no_search(self):
        answer, _, _ = await _discover(_reading(), discovery=True, answer="no")

        assert isinstance(answer, CompleteConversationEvent)

    def test_the_declined_notice_is_translated(self):
        texts = {AgentLocaleHandler(locale)("agent.knowledge_extraction_agent.messages.declined") for locale in LOCALES}
        assert len(texts) == len(LOCALES)


CONFIRMED_PLACE = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)


async def _plan(
    confirmed: ExtractionRequestAnswer | None,
    calls: list[ToolCallApprovedEvent],
    fallback: ExtractRecordsArguments | None = None,
) -> tuple[Any, AsyncMock]:
    """The plan step after a discovery search, with the request the user confirmed in the form."""
    run_context = _Thread()
    if confirmed is not None:
        await ExtractionRequestForm.confirm(run_context, confirmed)
    ask = AsyncMock(return_value=fallback)
    with (
        patch(SCOPE_OF, return_value=_scope()),
        patch(f"{WHOLE}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=_listing())),
        patch(
            "swiss_ai_hub.agent.agents.knowledge_extraction_agent.knowledge_extraction_agent.SelectionFallback.ask", ask
        ),
    ):
        request = await KnowledgeExtractionAgent().plan_step(
            ToolLoopFinishedEvent(),
            _ctx(),
            _event(),
            agent_config=_config(knowledge_documents=_discovering(True)),
            displayer=_displayer(),
            t=T,
            run_context=run_context,
            decided=[_decided(0, *(call.tool_call_id for call in calls))],
            calls=calls,
            results=[_result(call.tool_call_id, name=call.name) for call in calls],
        )
    return request, ask


def _selecting(any_of: list[dict[str, Any]]) -> ToolCallApprovedEvent:
    arguments = {"any_of": any_of, "fields": "supplier", "instructions": "only hardware", "row_terms": "Rack"}
    return ToolCallApprovedEvent(tool_call_id="c1", name=SELECT, arguments=arguments, kind="function")


class TestConfirmedRequestInDiscovery:
    @pytest.mark.asyncio
    async def test_a_confirmed_collection_keeps_the_selection_in_that_collection(self):
        collection = RequestedLocation(collection="finance/invoices", path_glob=None, path_regex=None)

        request, _ = await _plan(_reading(collection), [_selecting([{"content_query": "Hooli"}])])

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(collection="finance/invoices", content_query="Hooli")
        ]

    @pytest.mark.asyncio
    async def test_the_confirmed_values_and_condition_are_extracted_whatever_the_model_passed(self):
        request, _ = await _plan(_reading(), [_selecting([{"content_query": "Hooli"}])])

        assert (request.fields, request.instructions, request.row_terms) == (
            "item, amount",
            "only Hooli hardware",
            "Laptop|Server",
        )
        assert request.selection.any_of == [KnowledgeDocumentCriteria(content_query="Hooli")]

    @pytest.mark.asyncio
    async def test_the_confirmed_document_condition_wins_over_the_search(self):
        confirmed = _reading(document_condition="only signed versions")

        request, _ = await _plan(confirmed, [_selecting([{"content_query": "Hooli"}])])

        assert request.document_condition == "only signed versions"

    @pytest.mark.asyncio
    async def test_the_confirmed_kind_of_document_is_judged_on_what_the_search_selected(self):
        confirmed = _reading().model_copy(update={"kind_condition": "rental agreements"})

        request, _ = await _plan(confirmed, [_selecting([{"content_query": "Hooli"}])])

        assert request.document_kinds == ["rental agreements"]

    @pytest.mark.asyncio
    async def test_the_discovery_loop_is_told_the_document_condition(self):
        loop, _, _ = await _discover(_reading(document_condition="from Hooli"), discovery=True)

        assert loop.mode == ToolLoopMode.GATHER
        assert "**Document Condition:** from Hooli" in loop.history[-1].content.splitlines()

    @pytest.mark.asyncio
    async def test_a_selection_without_a_path_is_kept_within_the_confirmed_place(self):
        request, _ = await _plan(_reading(CONFIRMED_PLACE), [_selecting([{"content_query": "Hooli"}])])

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**", content_query="Hooli")
        ]

    @pytest.mark.asyncio
    async def test_the_confirmed_place_replaces_another_path_the_model_set(self):
        request, _ = await _plan(_reading(CONFIRMED_PLACE), [_selecting([{"path_glob": "invoices/**"}])])

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_a_selection_by_the_confirmed_place_is_kept_as_it_is(self):
        request, _ = await _plan(_reading(CONFIRMED_PLACE), [_selecting([{"path_glob": "invoices/2025/**"}])])

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_a_file_the_model_combined_with_the_confirmed_folder_does_not_empty_it(self):
        """The model joined the confirmed folder with a file the first message named, which matches nothing; the
        confirmed folder is read instead of being reported empty."""
        combined = [{"path_glob": "invoices/2025/q1/zugferd_Warenrechnung.pdf"}]

        request, _ = await _plan(_reading(CONFIRMED_PLACE), [_selecting(combined)])

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_documents_chosen_by_id_stay_chosen_at_the_confirmed_place(self):
        chosen = [{"document_ids": ["invoices/2025/q1/c.pdf", "other/2026/d.pdf"]}]

        request, _ = await _plan(_reading(CONFIRMED_PLACE), [_selecting(chosen)])

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**", document_ids=["invoices/2025/q1/c.pdf"])
        ]

    @pytest.mark.asyncio
    async def test_a_confirmed_place_without_documents_extracts_nothing_and_says_where(self):
        empty = RequestedLocation(collection=None, path_glob="archive/**", path_regex=None)

        answer, _ = await _plan(_reading(empty), [_selecting([{"path_glob": "invoices/**"}])])

        assert isinstance(answer, CompleteConversationEvent)
        assert "`archive/**`" in answer.stop.output_messages[-1].content

    @pytest.mark.asyncio
    async def test_several_confirmed_places_and_entries_select_each_entry_at_each_place(self):
        places = [CONFIRMED_PLACE, RequestedLocation(collection=None, path_glob=None, path_regex="2024")]
        selection = [{"content_query": "Hooli"}, {"content_query": "Acme"}]

        request, _ = await _plan(_reading(*places), [_selecting(selection)])

        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**", content_query="Hooli"),
            KnowledgeDocumentCriteria(path_regex="2024", content_query="Hooli"),
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**", content_query="Acme"),
            KnowledgeDocumentCriteria(path_regex="2024", content_query="Acme"),
        ]

    @pytest.mark.asyncio
    async def test_the_fallback_is_given_the_confirmed_request(self):
        search = ToolCallApprovedEvent(
            tool_call_id="c1", name="search_knowledge_content", arguments={"query": "Hooli"}, kind="function"
        )
        stated = ExtractRecordsArguments(any_of=[{"content_query": "Hooli"}], fields="supplier")

        request, ask = await _plan(_reading(CONFIRMED_PLACE), [search], fallback=stated)

        confirmed = ask.await_args.args[9]
        assert "**Location:** invoices/2025/**" in confirmed
        assert "**Filter Condition:** only Hooli hardware" in confirmed
        assert request.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**", content_query="Hooli")
        ]
        assert request.fields == "item, amount"

    @pytest.mark.asyncio
    async def test_without_a_confirmed_request_the_models_selection_stands(self):
        request, ask = await _plan(None, [_selecting([{"path_glob": "other/**"}])])

        assert (request.fields, request.instructions) == ("supplier", "only hardware")
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="other/**")]
        ask.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_the_confirmed_period_is_applied_to_the_selection(self):
        request, _ = await _plan(_dated_reading(), [_selecting([{"content_query": "Hooli"}])])

        assert request.selection.path_date_range == YEAR_2025
        assert request.selection.any_of == [KnowledgeDocumentCriteria(content_query="Hooli")]

    @pytest.mark.asyncio
    async def test_the_confirmed_period_is_applied_to_the_fallback_selection(self):
        search = ToolCallApprovedEvent(
            tool_call_id="c1", name="search_knowledge_content", arguments={"query": "Hooli"}, kind="function"
        )
        stated = ExtractRecordsArguments(any_of=[{"content_query": "Hooli"}], fields="supplier")

        request, ask = await _plan(_dated_reading(), [search], fallback=stated)

        ask.assert_awaited_once()
        assert request.selection.path_date_range == YEAR_2025

    @pytest.mark.asyncio
    async def test_without_a_confirmed_period_the_selection_has_none(self):
        request, _ = await _plan(_reading(), [_selecting([{"content_query": "Hooli"}])])

        assert request.selection.path_date_range is None

    @pytest.mark.parametrize("confirmed", [True, False], ids=["confirmed", "none-confirmed"])
    @pytest.mark.asyncio
    async def test_a_period_the_search_passes_never_replaces_the_confirmed_one(self, confirmed: bool):
        call = _selecting([{"path_glob": "invoices/2024/**"}])
        call.arguments.update(period_start="2024-01-01", period_end="2024-12-31")

        request, _ = await _plan(_dated_reading() if confirmed else _reading(), [call])

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2024/**")]
        assert request.selection.path_date_range == (YEAR_2025 if confirmed else None)

    @pytest.mark.parametrize("locale", LOCALES)
    def test_the_discovery_prompt_says_the_period_is_applied_to_the_paths_and_select_counts_before_it(
        self, locale: str
    ):
        prompt = AgentLocaleHandler(locale)("agent.knowledge_extraction_agent.prompt.instructions", scope="s")
        bullet = next(line for line in prompt.splitlines() if "period_start" in line)

        assert "select_knowledge_documents" in bullet
        assert "list_knowledge_documents" in bullet
        if locale == "en":
            assert "select_knowledge_documents counts documents before the period is applied" in bullet

    @pytest.mark.parametrize("locale", LOCALES)
    def test_the_fallback_prompt_offers_no_year_glob(self, locale: str):
        prompt = AgentLocaleHandler(locale)("agent.knowledge_extraction_agent.prompt.select_now")

        assert "2025/**" not in prompt
        assert "content_query" in prompt

    def test_the_fallback_prompt_shows_the_confirmed_request_in_every_locale(self):
        for locale in LOCALES:
            prompt = AgentLocaleHandler(locale)("agent.knowledge_extraction_agent.prompt.select_now")
            assert "{% if confirmed %}" in prompt
            assert "{{ confirmed }}" in prompt


HOOLI_CONTRACTS = DocumentMetadataFilter(
    types=[DocumentType.CONTRACT],
    conditions=[DocumentAttributeCondition(attribute=DocumentAttribute.PARTIES, contains="Hooli")],
)


def _typed_reading() -> ExtractionRequestAnswer:
    return _reading(document_condition="contracts with Hooli").model_copy(
        update={"document_types": HOOLI_CONTRACTS.types, "attribute_conditions": HOOLI_CONTRACTS.conditions}
    )


class TestMetadataFilter:
    """#2348: the types and values the request names narrow the documents in both modes."""

    @pytest.mark.asyncio
    async def test_the_confirmed_whole_scope_extraction_filters_by_type_and_value(self):
        request, _, _ = await _discover(_typed_reading(), message="Hardware in the contracts with Hooli")

        assert request.selection.metadata_filter == HOOLI_CONTRACTS
        assert request.document_condition == "contracts with Hooli"

    @pytest.mark.asyncio
    async def test_a_type_the_message_does_not_name_is_dropped(self):
        request, _, _ = await _discover(_typed_reading(), message="Hooli hardware")

        assert request.selection.metadata_filter == HOOLI_CONTRACTS.model_copy(update={"types": []})

    @pytest.mark.asyncio
    async def test_the_confirmed_filter_is_set_on_the_discovered_selection(self):
        request, _ = await _plan(_typed_reading(), [_selecting([{"content_query": "Hooli"}])])

        assert request.selection.metadata_filter == HOOLI_CONTRACTS

    @pytest.mark.asyncio
    async def test_a_request_naming_no_type_extracts_without_a_filter(self):
        request, _, _ = await _discover(_reading())

        assert request.selection.metadata_filter is None


class TestProfileCondition:
    """A condition in the profile's instructions holds in every path of the agent (aihub-core-private#609)."""

    HOOLI = ProfileCondition(document_condition="contracts with Hooli")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("asks", [True, False])
    @pytest.mark.parametrize("discovery", [True, False])
    async def test_a_contradicting_request_is_answered_without_a_form_a_search_or_an_extraction(
        self, profile_reading: AsyncMock, asks: bool, discovery: bool
    ):
        profile_reading.return_value = self.HOOLI
        reading = _reading().model_copy(update={"profile_conflict": "Initech"})

        answer, _, _ = await _discover(reading, message="Contracts with Initech", asks=asks, discovery=discovery)

        assert isinstance(answer, CompleteConversationEvent)
        content = answer.stop.output_messages[-1].content
        assert "contracts with Hooli" in content
        assert "Initech" in content

    @pytest.mark.asyncio
    async def test_the_form_shows_the_condition_and_dropping_the_document_condition_keeps_it(
        self, profile_reading: AsyncMock
    ):
        profile_reading.return_value = self.HOOLI
        form, _, _ = await _discover(_reading(document_condition="only signed versions"), answer=None)
        assert "**Condition from the profile:** contracts with Hooli" in form.question

        dropped = json.dumps({"documents": {"type": "option", "option_index": 1}})
        request, _, _ = await _discover(_reading(document_condition="only signed versions"), answer=dropped)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.document_condition == "contracts with Hooli"

    @pytest.mark.asyncio
    async def test_the_discovery_loop_is_told_the_condition(self, profile_reading: AsyncMock):
        profile_reading.return_value = self.HOOLI

        loop, _, _ = await _discover(_reading(), discovery=True, asks=False)

        assert "**Condition from the profile:** contracts with Hooli" in loop.model_dump_json()

    @pytest.mark.asyncio
    async def test_the_searchs_selection_is_extracted_with_the_condition(self):
        confirmed = _reading(document_condition="only signed versions").model_copy(
            update={"profile_condition": self.HOOLI}
        )

        request, _ = await _plan(confirmed, [_selecting([{"content_query": "Hooli"}])])

        assert "contracts with Hooli" in (request.document_condition or "")
        assert "only signed versions" in (request.document_condition or "")

    @pytest.mark.asyncio
    async def test_unreadable_instructions_are_named_instead_of_asking_for_another_request(
        self, profile_reading: AsyncMock
    ):
        profile_reading.return_value = None

        answer, _, _ = await _discover(_reading())

        assert isinstance(answer, CompleteConversationEvent)
        content = answer.stop.output_messages[-1].content
        assert content == T("agent.knowledge_extraction_agent.messages.unreadable_instructions")

    @pytest.mark.asyncio
    async def test_instructions_unreadable_after_a_form_correction_are_named_too(self, profile_reading: AsyncMock):
        profile_reading.side_effect = [ProfileCondition(), None]

        answer, _, _ = await _discover(_reading(), answer="Document Condition: only signed versions", reread=_reading())

        assert isinstance(answer, CompleteConversationEvent)
        content = answer.stop.output_messages[-1].content
        assert content == T("agent.knowledge_extraction_agent.messages.unreadable_instructions")
