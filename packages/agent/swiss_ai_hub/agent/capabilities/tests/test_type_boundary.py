"""The profile's document types as the boundary every tool, reading and extraction stays within (#573)."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent, ToolCallApprovedEvent, ToolResultEvent
from swiss_ai_hub.core.generative_ai import (
    DocumentMetadataFilter,
    DocumentType,
    KnowledgeDocument,
    KnowledgeDocumentListing,
    KnowledgeDocumentSelectionResult,
    KnowledgeDocumentSummary,
    LLMConfig,
)
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_reading import ExtractionCallReading
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner import ExtractionPlanner
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tests.test_knowledge_document_tools import FINANCE, SCOPE, TOOLS, _summary, _tools
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_sample import SampleConfig, _Thread
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"
PLANNER = "swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner"
CONTRACTS = [DocumentType.CONTRACT]


def _typed(path: str, kind: str | None) -> KnowledgeDocumentSummary:
    return _summary(path).model_copy(update={"document_type": kind, "document_types": [kind] if kind else []})


def _scope(types: list[DocumentType] | None = None) -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="Finance")],
        restricting_types=types or [],
    )


def _reading(*types: DocumentType) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=[],
        fields="party, notice period",
        instructions=None,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
        document_types=list(types),
    )


LISTING = KnowledgeDocumentListing.from_summaries(
    [
        _typed("a/contract.pdf", "contract"),
        _typed("a/sla.pdf", "service_level_agreement"),
        _typed("a/invoice.pdf", "invoice"),
        _typed("a/unknown.pdf", None),
    ]
)


class TestScope:
    def test_the_scope_keeps_its_types_related_ones_and_unclassified_documents(self):
        allowed = _scope(CONTRACTS).allowed(LISTING)

        assert [document.path for document in allowed.documents] == ["a/contract.pdf", "a/sla.pdf", "a/unknown.pdf"]
        assert _scope().allowed(LISTING) == LISTING

    def test_the_profiles_stored_types_become_the_scopes_ignoring_unknown_ones_and_other(self):
        assert KnowledgeDocumentScope.types_of(["contract", "retired_type", "other"]) == CONTRACTS
        assert KnowledgeDocumentScope.types_of(None) == []

    def test_the_model_is_told_the_types_its_tools_stay_within(self):
        assert "only documents of type contract, a related type or none recorded" in _scope(CONTRACTS).describe()

    def test_a_strict_scope_tells_the_model_only_its_type(self):
        strict = _scope(CONTRACTS).model_copy(update={"strict_types": True})

        assert "only documents of type contract." in strict.describe()


class TestRefusal:
    def test_a_request_only_for_types_outside_the_profile_is_refused_naming_both(self):
        refusal = TypeBoundary.refusal(_reading(DocumentType.INVOICE), _scope(CONTRACTS), T)

        assert refusal is not None
        assert "reads only contract documents" in refusal
        assert "does not read invoice" in refusal

    @pytest.mark.parametrize(
        ("types", "scope_types"),
        [
            ((DocumentType.CONTRACT, DocumentType.INVOICE), CONTRACTS),
            ((DocumentType.SERVICE_LEVEL_AGREEMENT,), CONTRACTS),
            ((), CONTRACTS),
            ((DocumentType.INVOICE,), []),
        ],
        ids=["one-inside", "related", "no-type-named", "no-boundary"],
    )
    def test_a_request_naming_a_type_inside_the_boundary_or_none_goes_ahead(
        self, types: tuple[DocumentType, ...], scope_types: list[DocumentType]
    ):
        assert TypeBoundary.refusal(_reading(*types), _scope(scope_types), T) is None

    def test_the_reading_is_shown_the_types_outside_the_boundary_so_it_can_name_them(self):
        lines = TypeBoundary.outside_lines(_scope(CONTRACTS))

        assert "- invoice (none in scope: this agent does not read it): -" in lines
        assert "- contract " not in lines
        assert "service_level_agreement" not in lines
        assert TypeBoundary.outside_lines(_scope()) == ""

    def test_the_understood_request_names_the_profiles_types(self):
        text = UnderstoodRequest.text(_reading(), _scope(CONTRACTS), False, T)

        assert "- **Document types:** contract, and documents of a related or no recorded type" in text

    def test_a_strict_profile_is_understood_as_reading_only_its_type(self):
        strict = _scope(CONTRACTS).model_copy(update={"strict_types": True})

        text = UnderstoodRequest.text(_reading(), strict, False, T)

        assert "- **Document type:** contract only" in text
        assert "related" not in text

    def test_a_strict_profile_shows_related_types_as_outside_the_boundary(self):
        strict = _scope(CONTRACTS).model_copy(update={"strict_types": True})

        lines = TypeBoundary.outside_lines(strict)

        assert "- service_level_agreement (none in scope: this agent does not read it)" in lines
        assert "- contract " not in lines


class TestReading:
    @pytest.mark.asyncio
    async def test_the_reading_sees_outside_types_and_keeps_a_type_the_profile_instructions_name(self):
        ask = AsyncMock(return_value=_reading())
        profile = AsyncMock(return_value=ProfileCondition(document_types=CONTRACTS))
        history = [ChatMessage(role=MessageRole.USER, content="notice periods with Hooli")]

        with (
            patch(f"{WHOLE}.ExtractionRequestReading.ask", ask),
            patch(f"{WHOLE}.ProfileInstructionReading.ask", profile),
        ):
            reading = await WholeScopeRequest.read(
                history,
                _scope(CONTRACTS),
                _scope(CONTRACTS).allowed(LISTING),
                LLMConfig(model_name="text-generation/dummy"),
                "Read only the supplier contracts.",
                False,
                MagicMock(),
                None,
                T,
            )

        assert reading is not None
        assert reading.selection.metadata_filter == DocumentMetadataFilter(types=CONTRACTS)
        types_shown = ask.await_args.kwargs["document_types"]
        assert "- contract (1)" in types_shown
        assert "- invoice (none in scope" in types_shown

    @pytest.mark.asyncio
    async def test_a_tool_call_for_types_outside_the_profile_goes_back_to_the_model_unread(self):
        call = ToolCallApprovedEvent(tool_call_id="c1", name="extract_records", arguments={}, kind="capability")
        read = AsyncMock(return_value=_reading(DocumentType.INVOICE))
        config = SampleConfig(
            agent_id="tables",
            name=LocaleString(en="Tables"),
            description=LocaleString(en="Tables"),
            llm=LLMConfig(model_name="text-generation/dummy"),
        )

        with patch(f"{WHOLE}.WholeScopeRequest.read", read):
            result = await ExtractionCallReading.read(
                call, "all invoices", _scope(CONTRACTS), LISTING, config, MagicMock(), None, T, "all invoices"
            )

        assert isinstance(result, ToolResultEvent)
        assert "does not read invoice" in result.content


class TestTools:
    @pytest.mark.asyncio
    async def test_a_listing_leaves_out_documents_of_types_outside_the_profile(self):
        with (
            patch(SCOPE, AsyncMock(return_value=_scope(CONTRACTS))),
            patch(f"{TOOLS}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=LISTING)),
        ):
            text = await _tools().list_knowledge_documents(path_glob="**")

        assert "a/contract.pdf" in text
        assert "a/unknown.pdf" in text
        assert "a/invoice.pdf" not in text

    @pytest.mark.asyncio
    async def test_reading_a_document_of_a_type_outside_the_profile_is_refused(self):
        document = KnowledgeDocument(
            summary=_typed("a/invoice.pdf", "invoice"), text="x", text_length=1, start=0, end=1
        )
        load = AsyncMock(return_value=document)
        tools = _tools()
        with (
            patch(SCOPE, AsyncMock(return_value=_scope(CONTRACTS))),
            patch(f"{TOOLS}.KnowledgeDocumentReader.load_document", load),
        ):
            with pytest.raises(LookupError, match="No access"):
                await tools.read_knowledge_document(document_id="a-invoice.pdf")


class TestPlanner:
    @pytest.mark.asyncio
    async def test_the_extraction_resolves_within_the_profiles_types(self):
        resolve = AsyncMock(return_value=KnowledgeDocumentSelectionResult(documents=[]))
        config = SampleConfig(
            agent_id="tables",
            name=LocaleString(en="Tables"),
            description=LocaleString(en="Tables"),
            llm=LLMConfig(model_name="text-generation/dummy"),
            knowledge_documents=KnowledgeDocumentConfig(enabled=True, document_types=["contract"]),
        )
        request = ExtractRecordsEvent(selection=_reading().selection, fields="party", collections=[FINANCE])

        with patch(f"{PLANNER}.KnowledgeDocumentSelector.resolve", resolve):
            await ExtractionPlanner.plan(request, config, MagicMock(), T, _Thread(), None, asks=False)

        assert resolve.await_args.kwargs["restricting_types"] == CONTRACTS
