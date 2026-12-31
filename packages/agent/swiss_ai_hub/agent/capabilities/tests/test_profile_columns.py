"""A profile's columns lead every table it extracts (#573 follow-up): a request adds columns after them, never drops
one, in the agent's own reading and in `extract_records` alike, and the request as understood names them apart."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import ToolCallApprovedEvent, ToolResultEvent
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_reading import ExtractionCallReading
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_config import RecordExtractionConfig
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request import WholeScopeRequest
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_sample import SampleConfig
from swiss_ai_hub.agent.capabilities.tests.test_type_boundary import LISTING, _scope
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"
INVOICE_COLUMNS = "invoice number, date, supplier, total"


def _reading(fields: str) -> ExtractionRequestAnswer:
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=[],
        fields=fields,
        instructions=None,
        calculation=None,
        document_kind=None,
        row_terms=None,
        document_terms=None,
    )


class TestMerge:
    def test_the_profiles_columns_come_first_and_the_requests_follow(self):
        merged = _reading("VAT rate, due date").with_profile_columns(INVOICE_COLUMNS)

        assert merged.fields == "invoice number, date, supplier, total, VAT rate, due date"

    def test_a_column_the_request_repeats_is_listed_once(self):
        merged = _reading("Supplier; total\nVAT rate").with_profile_columns(INVOICE_COLUMNS)

        assert merged.fields == "invoice number, date, supplier, total, VAT rate"

    def test_a_request_naming_no_column_gets_the_profiles(self):
        assert _reading("").with_profile_columns(INVOICE_COLUMNS).fields == INVOICE_COLUMNS

    @pytest.mark.parametrize("columns", [None, "", " , "])
    def test_a_profile_without_columns_leaves_the_request_as_read(self, columns: str | None):
        reading = _reading("amount, date")

        assert reading.with_profile_columns(columns) is reading


class TestForm:
    def test_the_shared_form_leaves_the_columns_out(self):
        assert RecordExtractionConfig.as_form().columns == ""

    @pytest.mark.parametrize(("stored", "expected"), [("", None), ("  ", None), (" a, b ", "a, b")])
    def test_the_stored_columns_are_read_trimmed(self, stored: str, expected: str | None):
        assert RecordExtractionConfig(columns=stored).profile_columns == expected


class TestReading:
    @pytest.mark.asyncio
    async def test_the_reading_is_told_the_profiles_columns_and_leads_with_them(self):
        ask = AsyncMock(return_value=_reading("VAT rate"))
        history = [ChatMessage(role=MessageRole.USER, content="invoices from Hooli in 2025, with the VAT rate")]

        with patch(f"{WHOLE}.ExtractionRequestReading.ask", ask):
            reading = await WholeScopeRequest.read(
                history,
                _scope(),
                LISTING,
                LLMConfig(model_name="text-generation/dummy"),
                None,
                False,
                MagicMock(),
                None,
                T,
                profile_columns=INVOICE_COLUMNS,
            )

        assert ask.await_args.kwargs["profile_columns"] == INVOICE_COLUMNS
        assert reading is not None
        assert reading.fields == f"{INVOICE_COLUMNS}, VAT rate"

    @pytest.mark.asyncio
    async def test_a_tool_call_naming_no_column_extracts_the_profiles_instead_of_going_back(self):
        call = ToolCallApprovedEvent(tool_call_id="c1", name="extract_records", arguments={}, kind="capability")
        config = SampleConfig(
            agent_id="tables",
            name=LocaleString(en="Tables"),
            description=LocaleString(en="Tables"),
            llm=LLMConfig(model_name="text-generation/dummy"),
            record_extraction=RecordExtractionConfig(columns=INVOICE_COLUMNS),
        )

        with patch(f"{WHOLE}.ExtractionRequestReading.ask", AsyncMock(return_value=_reading(""))):
            reading = await ExtractionCallReading.read(
                call, "invoices from Hooli in 2025", _scope(), LISTING, config, MagicMock(), None, T, ""
            )

        assert not isinstance(reading, ToolResultEvent)
        assert reading.fields == INVOICE_COLUMNS


class TestUnderstood:
    def test_the_profiles_columns_are_named_apart(self):
        reading = _reading("VAT rate").with_profile_columns(INVOICE_COLUMNS)

        text = UnderstoodRequest.text(reading, _scope(), False, T, INVOICE_COLUMNS)

        assert f"- **Columns from the profile:** {INVOICE_COLUMNS}" in text.splitlines()

    def test_without_profile_columns_no_line_names_them(self):
        assert "Columns from the profile" not in UnderstoodRequest.text(_reading("amount"), _scope(), False, T)
