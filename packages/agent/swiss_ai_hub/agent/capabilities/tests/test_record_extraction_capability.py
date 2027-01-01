"""One table across many knowledge documents: documents are extracted in parallel and joined per extraction, a
document that fails is listed rather than fatal, the table names the file of every row, and rows travel by reference:
each document's rows and the whole table are stored as files, the events carry a key and a preview."""

import asyncio
import contextlib
import functools
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    ChatFeature,
    ExtractRecordsEvent,
    LLMEvent,
    Message,
    RecordsExtractedEvent,
    RunToolLoopEvent,
    StopEvent,
    ToolCallApprovedEvent,
    ToolCallsDecidedEvent,
    ToolLoopMode,
    ToolLoopState,
    ToolResultEvent,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentAttribute,
    DocumentAttributeCondition,
    DocumentExtractionResult,
    DocumentMatch,
    DocumentMetadataCounts,
    DocumentMetadataFilter,
    DocumentType,
    ExtractedTableFile,
    ExtractedTableMarkup,
    ExtractionFileStore,
    KnowledgeDocument,
    KnowledgeDocumentCriteria,
    KnowledgeDocumentListing,
    KnowledgeDocumentSelection,
    KnowledgeDocumentSelectionResult,
    KnowledgeDocumentSummary,
    LLMConfig,
    PathDateCounts,
    PathDateRange,
    RecordField,
    RecordProvenance,
    RecordSchema,
)
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_config import KnowledgeDocumentConfig
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tools import KnowledgeDocumentTools
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.document_extracted_event import DocumentExtractedEvent
from swiss_ai_hub.agent.capabilities.record_extraction.document_extraction_requested_event import (
    DocumentExtractionRequestedEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.document_record_extraction import DocumentRecordExtraction
from swiss_ai_hub.agent.capabilities.record_extraction.extract_records_request import ExtractRecordsRequest
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    READ_EXTRACTED_TABLE_ROWS_TOOL,
    ExtractedTableTools,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_request_event import (
    ExtractionCallFormRequestEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_form_response_event import (
    ExtractionCallFormResponseEvent,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_call_reading import ExtractionCallReading
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner import ExtractionPlanner
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_run import ExtractionRun
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_table import (
    CELL_CHARACTERS,
    PREVIEW_BYTES,
    PREVIEW_CHARACTERS,
    PREVIEW_ROWS,
    ExtractionTable,
)
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.reading_heartbeat import ReadingHeartbeat
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction import (
    RecordExtraction,
    answers_an_extraction_call,
    every_document_answered,
)
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_config import RecordExtractionConfig
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.record_extraction.record_selection_tools import RecordSelectionTools
from swiss_ai_hub.agent.capabilities.record_extraction.records_tool_result import (
    CHANGED_IN_FORM,
    MATCHES_MAY_BE_MISSING,
    NO_TABLE_FOR_THE_CHANGE,
    RecordsToolResult,
)
from swiss_ai_hub.agent.capabilities.record_extraction.understood_request import UnderstoodRequest
from swiss_ai_hub.agent.capabilities.requested_features import RequestedFeatures
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_tools import RUN_COMMAND_TOOL, SandboxTools
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_workspace import SandboxWorkspace
from swiss_ai_hub.agent.capabilities.tool_loop.request_change import RequestChange
from swiss_ai_hub.agent.capabilities.tool_loop.request_changes import RequestChanges
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.workflow.decorators.step import step

T = AgentLocaleHandler("en")
FINANCE = BucketNamespacePair(bucket_name="finance-db", namespace_name="invoices")
LEGAL = BucketNamespacePair(bucket_name="legal-db", namespace_name="contracts")
PLANNER = "swiss_ai_hub.agent.capabilities.record_extraction.extraction_planner"
EXTRACTION = "swiss_ai_hub.agent.capabilities.record_extraction.document_record_extraction"
SELECTOR = "swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selector"
SCOPE_OF = "swiss_ai_hub.agent.capabilities.record_extraction.record_extraction.KnowledgeDocumentScope.of"
SCHEMA = RecordSchema(
    fields=[
        RecordField(name="item", type="string", description="The billed item."),
        RecordField(name="amount", type="number", description="The amount in CHF."),
    ]
)


class TableConfig(RecordExtractionFields, AgentConfig):
    pass


class _Store:
    """`ExtractionFileStore` in memory: the rows each document stored and every table written."""

    def __init__(self) -> None:
        self.stored_rows: dict[str, list[dict[str, Any]]] = {}
        self.tables: list[tuple[str, str, list[str], list[list[Any]]]] = []
        self.put_rows = AsyncMock(side_effect=self._put_rows)
        self.rows = AsyncMock(side_effect=self._rows)
        self.put_table = AsyncMock(side_effect=self._put_table)

    async def _put_rows(self, extraction_id: str, request_id: str, rows: list[dict[str, Any]]) -> str:
        key = f"record-extraction/{extraction_id}/rows/{request_id}.json"
        self.stored_rows[key] = rows
        return key

    async def _rows(self, key: str) -> list[dict[str, Any]]:
        return self.stored_rows[key]

    async def _put_table(
        self, extraction_id: str, filename: str, columns: list[str], rows: list[list[Any]], owner: Any = None
    ) -> ExtractedTableFile:
        self.tables.append((extraction_id, filename, columns, rows))
        return ExtractedTableFile(
            bucket="agent-files",
            key=f"record-extraction/{extraction_id}/{filename}",
            filename=filename,
            size=100,
            row_count=len(rows),
        )

    @contextlib.contextmanager
    def patched(self) -> Iterator["_Store"]:
        with (
            patch.object(ExtractionFileStore, "put_rows", self.put_rows),
            patch.object(ExtractionFileStore, "rows", self.rows),
            patch.object(ExtractionFileStore, "put_table", self.put_table),
        ):
            yield self


@pytest.fixture
def store() -> Iterator[_Store]:
    with _Store().patched() as patched:
        yield patched


def _config(**settings: Any) -> TableConfig:
    return TableConfig(
        agent_id="tables",
        name=LocaleString(en="Tables"),
        description=LocaleString(en="Tables fixture"),
        llm=LLMConfig(model_name="text-generation/main"),
        knowledge_documents=KnowledgeDocumentConfig(enabled=True, path_glob="invoices/**"),
        record_extraction=RecordExtractionConfig(**settings),
    )


def _summary(path: str, collection: BucketNamespacePair = FINANCE) -> KnowledgeDocumentSummary:
    return KnowledgeDocumentSummary(
        id=path.replace("/", "-"),
        collection=collection,
        collection_name=f"{collection.bucket_name}/{collection.namespace_name}",
        path=path,
        filename=path.rsplit("/", 1)[-1],
        title=path,
        file_type="pdf",
        updated_at=datetime(2025, 1, 1, tzinfo=UTC),
    )


def _run(extraction_id: str = "x1", file_count: int = 2, **fields: Any) -> ExtractionRun:
    return ExtractionRun(extraction_id=extraction_id, file_count=file_count, field_names=SCHEMA.field_names, **fields)


def _result(
    run: ExtractionRun, path: str, rows: list[dict[str, Any]] | None = None, store: _Store | None = None, **fields: Any
) -> DocumentExtractedEvent:
    """A document's result; its rows are stored in `store`, as the extraction step stores them."""
    request_id = f"req-{run.extraction_id}-{path}"
    rows = rows or []
    stored: dict[str, Any] = {}
    if rows and store is not None:
        key = f"record-extraction/{run.extraction_id}/rows/{request_id}.json"
        store.stored_rows[key] = rows
        unsure = sum(1 for row in rows if row.get(RecordSchema.MATCH_FIELD) == RecordSchema.MATCH_UNSURE)
        stored = {"rows_key": key, "row_count": len(rows), "unsure_count": unsure}
    return DocumentExtractedEvent(run=run, request_event_id=request_id, document=_summary(path), **{**stored, **fields})


_DISCOUNT_FIELDS = ["item", "amount_before_discount", "discount_percent", "amount_after_discount"]
_WIDE_FIELDS = [f"field_{index}" for index in range(12)]


def _wide_run() -> ExtractionRun:
    """A run with enough columns that capped cells still add up past the preview's budget."""
    return ExtractionRun(extraction_id="x1", file_count=1, field_names=_WIDE_FIELDS)


def _wide_row(character: str, index: int) -> dict[str, Any]:
    return {**{name: character * CELL_CHARACTERS for name in _WIDE_FIELDS}, "field_0": f"{index}"}


def _selection() -> KnowledgeDocumentSelection:
    return KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria(path_glob="invoices/2025/**")])


_YEAR_2025 = PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
_PERIOD_WORDS = "dated between 2025-01-01 and 2025-12-31"
UNDATED_TABLE = f"table_{date.today().isoformat()}.csv"


def _dated_selection() -> KnowledgeDocumentSelection:
    return _selection().model_copy(update={"path_date_range": _YEAR_2025})


def _body_lines(table: str) -> list[str]:
    return [line for line in table.splitlines() if line.startswith("|")][2:]


class TestJoin:
    @pytest.mark.asyncio
    async def test_the_join_waits_for_every_document_of_its_extraction(self):
        run = _run()
        first = _result(run, "a.pdf")

        assert not await every_document_answered(first, [first], None)
        second = _result(run, "b.pdf")
        assert await every_document_answered(second, [first, second], None)

    @pytest.mark.asyncio
    async def test_another_extractions_results_do_not_count(self):
        mine, other = _run("x1"), _run("x2")
        first = _result(mine, "a.pdf")
        foreign = [_result(other, "a.pdf"), _result(other, "b.pdf")]

        assert not await every_document_answered(first, [first, *foreign], None)

    @pytest.mark.asyncio
    async def test_a_result_delivered_twice_counts_once(self):
        first = _result(_run(), "a.pdf")

        assert not await every_document_answered(first, [first, first], None)

    @pytest.mark.asyncio
    async def test_an_assembled_extraction_is_not_joined_again(self):
        run = _run()
        results = [_result(run, "a.pdf"), _result(run, "b.pdf")]
        done = RecordsExtractedEvent(extraction_id="x1", summary="done")

        assert not await every_document_answered(results[1], results, [done])


class TestTable:
    @pytest.mark.asyncio
    async def test_the_assembled_table_is_stored_for_the_runs_user(self, store: _Store):
        run, user = _run(), fake_user()
        result = _result(run, "a.pdf", [{"item": "x", "amount": 1}], store)

        await RecordExtraction.assemble_table_step(MagicMock(), result, [result], T, user=user)

        assert store.put_table.await_args.kwargs["owner"] == user

    @pytest.mark.asyncio
    async def test_every_row_names_its_file_and_the_whole_table_is_stored_as_a_file(self, store: _Store):
        run = _run()
        results = [
            _result(run, "invoices/b.pdf", [{"item": "Laptop", "amount": 900}], store),
            _result(run, "invoices/a.pdf", [{"item": "Rack", "amount": 1200}, {"item": "Cable", "amount": 20}], store),
        ]

        table = await ExtractionTable.assemble(run, results, T)

        assert table.columns == ["Path", "File", "Item", "Amount"]
        assert table.table.startswith('[aihub-extracted-table]: # "rows=3"')
        assert _body_lines(table.table) == [
            "| invoices/a.pdf | a.pdf | Cable | 20 |",
            "| invoices/b.pdf | b.pdf | Laptop | 900 |",
            "| invoices/a.pdf | a.pdf | Rack | 1200 |",
        ]
        assert (table.file_count, table.row_count, table.total_row_count, table.truncated) == (2, 3, 3, False)
        assert store.tables == [
            (
                "x1",
                UNDATED_TABLE,
                ["Path", "File", "Item", "Amount"],
                [
                    ["invoices/a.pdf", "a.pdf", "Cable", 20],
                    ["invoices/b.pdf", "b.pdf", "Laptop", 900],
                    ["invoices/a.pdf", "a.pdf", "Rack", 1200],
                ],
            )
        ]
        assert table.file is not None
        assert (table.file.filename, table.file.row_count) == (UNDATED_TABLE, 3)
        assert "**Shown here:**" not in table.summary
        assert table.sums == "**Sums over all 3 rows:** Amount 2120"
        assert "Sums over" not in table.summary

    @pytest.mark.asyncio
    async def test_contracts_sort_by_their_date_and_not_by_collection_or_path(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=2, field_names=["date", "issuer"], show_collection=True)
        results = [
            _result(run, "a.pdf", [{"date": "2025-10-01", "issuer": "Acme"}], store),
            _result(run, "b.pdf", [{"date": "2024-02-01", "issuer": "Hooli"}], store),
        ]

        await ExtractionTable.assemble(run, results, T)

        assert [row[3:] for row in store.tables[0][3]] == [["2024-02-01", "Hooli"], ["2025-10-01", "Acme"]]

    @pytest.mark.asyncio
    async def test_a_first_column_without_any_value_leaves_the_order_to_the_next(self, store: _Store):
        run = _run()
        results = [
            _result(run, "a.pdf", [{"item": None, "amount": 10}], store),
            _result(run, "b.pdf", [{"item": None, "amount": 2}], store),
        ]

        await ExtractionTable.assemble(run, results, T)

        assert [row[3] for row in store.tables[0][3]] == [2, 10]

    @pytest.mark.asyncio
    async def test_the_preview_shows_the_first_rows_of_the_file(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": f"item {index:03}", "amount": index} for index in reversed(range(PREVIEW_ROWS + 50))]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        shown = [line.split(" | ")[2] for line in _body_lines(table.table)]
        assert shown == [row[2] for row in store.tables[0][3][:PREVIEW_ROWS]]
        assert shown[0] == "item 000"

    @pytest.mark.asyncio
    async def test_the_sums_cover_every_row_not_only_the_preview(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": f"item {index}", "amount": 2} for index in range(PREVIEW_ROWS + 50)]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.sums == "**Sums over all 150 rows:** Amount 300"

    @pytest.mark.asyncio
    async def test_a_sample_gives_no_sums_since_they_are_not_the_selection_s(self, store: _Store):
        run = _run(file_count=1, sample=True)

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)

        assert table.sums == ""
        assert "Sums over" not in table.summary

    @pytest.mark.asyncio
    async def test_the_sums_with_unsure_rows_say_they_include_them(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": "Rack", "amount": 1, "record_match": "unsure"}, {"item": "Cable", "amount": 2}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.sums == "**Sums over all 2 rows, the 1 rows marked unsure included:** Amount 3"

    @pytest.mark.asyncio
    async def test_sums_in_several_currencies_are_split_and_say_so(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=["item", "amount", "currency"])
        rows = [
            {"item": "Rack", "amount": 100, "currency": "CHF"},
            {"item": "Cable", "amount": 50, "currency": "EUR"},
            {"item": "Screen", "amount": 20, "currency": "chf"},
        ]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.sums.startswith("**Sums over all 3 rows:** Amount 50 EUR, 120 CHF The rows hold several")
        assert "(Currency)" in table.sums
        assert "170" not in table.sums
        assert table.unit_columns == ["Currency"]

    @pytest.mark.asyncio
    async def test_rows_in_one_currency_name_no_unit_column(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=["item", "amount", "currency"])
        rows = [{"item": "Rack", "amount": 100, "currency": "CHF"}, {"item": "Desk", "amount": 20, "currency": "CHF"}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.unit_columns == []

    @pytest.mark.asyncio
    async def test_the_preview_shows_at_most_its_rows_and_the_file_holds_every_row(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": f"item {index}", "amount": index} for index in range(PREVIEW_ROWS + 50)]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert (table.row_count, table.total_row_count) == (PREVIEW_ROWS, 150)
        assert len(_body_lines(table.table)) == PREVIEW_ROWS
        assert table.table.startswith(f'[aihub-extracted-table]: # "rows={PREVIEW_ROWS}"')
        assert len(store.tables[0][3]) == 150
        assert "**Shown here:** the first 100 of 150 rows; the file holds all of them." in table.summary

    @pytest.mark.asyncio
    async def test_the_preview_stops_at_its_characters(self, store: _Store):
        run = _wide_run()
        rows = [_wide_row("x", index) for index in range(PREVIEW_ROWS)]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert 0 < table.row_count < PREVIEW_ROWS
        assert sum(len(line) + 1 for line in table.table.splitlines() if line.startswith("|")) <= PREVIEW_CHARACTERS
        assert table.total_row_count == PREVIEW_ROWS
        assert f"the first {table.row_count} of 100 rows" in table.summary

    @pytest.mark.asyncio
    async def test_the_preview_stops_at_its_serialized_bytes(self, store: _Store):
        run = _wide_run()
        rows = [_wide_row("ü", index) for index in range(PREVIEW_ROWS)]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        lines = [line for line in table.table.splitlines() if line.startswith("|")]
        assert 0 < table.row_count < PREVIEW_ROWS
        assert sum(ExtractionTable.serialized_bytes(line) for line in lines) <= PREVIEW_BYTES

    @pytest.mark.asyncio
    async def test_a_single_huge_row_is_still_shown(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=[f"field_{index}" for index in range(200)])
        rows = [{f"field_{index}": "ü" * 2000 for index in range(200)}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.row_count == 1

    @pytest.mark.asyncio
    async def test_long_cells_are_cut_in_the_preview_only(self, store: _Store):
        run = _run(file_count=1)

        table = await ExtractionTable.assemble(
            run, [_result(run, "a.pdf", [{"item": "y" * 2000, "amount": 1}], store)], T
        )

        assert f"| {'y' * (CELL_CHARACTERS - 1)}… | 1 |" in table.table
        assert store.tables[0][3][0][2] == "y" * 2000

    @pytest.mark.asyncio
    async def test_a_document_without_rows_counts_as_extracted_not_failed_and_is_named(self, store: _Store):
        run = _run()
        results = [_result(run, "a.pdf", [{"item": "Rack", "amount": 1}], store), _result(run, "b.pdf")]

        table = await ExtractionTable.assemble(run, results, T)

        assert (table.file_count, table.failed_count, table.row_count) == (2, 0, 1)
        assert "**No rows from:** b.pdf" in table.summary
        store.rows.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_failed_files_are_listed_under_the_table_and_not_as_without_rows(self, store: _Store):
        run = _run(file_count=3)
        results = [
            _result(run, "a.pdf", [{"item": "Rack", "amount": 1}], store),
            _result(run, "b.pdf", failure_reason="boom"),
            _result(run, "c.pdf"),
        ]

        table = await ExtractionTable.assemble(run, results, T)

        assert table.failed_count == 1
        assert "- b.pdf: boom" in table.summary
        assert "**No rows from:** c.pdf\n" in table.summary + "\n"
        assert "b.pdf" not in table.summary.split("**No rows from:**")[1].split("\n")[0]

    @pytest.mark.asyncio
    async def test_without_any_row_there_is_no_file_and_no_preview(self, store: _Store):
        run = _run()

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf"), _result(run, "b.pdf")], T)

        assert (table.table, table.file, table.total_row_count) == ("", None, 0)
        store.put_table.assert_not_awaited()
        store.rows.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_column_empty_in_every_row_is_left_out_of_the_preview_and_named(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": "Rack", "amount": None}, {"item": "Cable", "amount": " "}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.table.splitlines()[2] == "| Path | File | Item |"
        assert _body_lines(table.table) == ["| a.pdf | a.pdf | Cable |", "| a.pdf | a.pdf | Rack |"]
        assert table.columns == ["Path", "File", "Item", "Amount"]
        assert store.tables[0][2] == ["Path", "File", "Item", "Amount"]
        assert "**No values found for:** Amount. These columns are left out here; the file still has them." in (
            table.summary
        )

    @pytest.mark.asyncio
    async def test_an_empty_field_labelled_like_a_source_column_leaves_the_source_column_shown(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=["item", "file"])
        rows = [{"item": "Rack", "file": None}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.table.splitlines()[2] == "| Path | File | Item |"
        assert _body_lines(table.table) == ["| a.pdf | a.pdf | Rack |"]

    @pytest.mark.asyncio
    async def test_a_field_named_like_a_column_the_table_adds_gets_a_number(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=["file", "item", "Item"])
        rows = [{"file": "scan-7", "item": "Rack", "Item": "Cable"}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.table.splitlines()[2] == "| Path | File | File 2 | Item | Item 2 |"
        assert _body_lines(table.table) == ["| a.pdf | a.pdf | scan-7 | Rack | Cable |"]

    @pytest.mark.asyncio
    async def test_a_column_with_one_value_stays_in_the_preview(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": "Rack", "amount": None}, {"item": "Cable", "amount": 20}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert _body_lines(table.table) == ["| a.pdf | a.pdf | Cable | 20 |", "| a.pdf | a.pdf | Rack |  |"]
        assert "No values found" not in table.summary

    @pytest.mark.asyncio
    async def test_a_result_delivered_twice_adds_its_rows_once(self, store: _Store):
        run = _run(file_count=1)
        result = _result(run, "a.pdf", [{"item": "Rack", "amount": 1}], store)

        table = await ExtractionTable.assemble(run, [result, result], T)

        assert (table.file_count, table.total_row_count) == (1, 1)

    @pytest.mark.asyncio
    async def test_cells_cannot_break_the_preview(self, store: _Store):
        run = _run(file_count=1)

        table = await ExtractionTable.assemble(
            run, [_result(run, "a.pdf", [{"item": "a|b\nc", "amount": None}], store)], T
        )

        assert "| a.pdf | a.pdf | a\\|b c |\n" in f"{table.table}\n"
        assert store.tables[0][3][0][2:] == ["a|b\nc", None]

    @pytest.mark.asyncio
    async def test_a_table_spanning_collections_names_each_rows_collection(self, store: _Store):
        run = _run(file_count=1, show_collection=True)

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)

        assert table.columns[0] == "Collection"
        assert "| finance-db/invoices | a.pdf |" in table.table
        assert store.tables[0][2][0] == "Collection"
        assert store.tables[0][3][0][0] == "finance-db/invoices"

    @pytest.mark.asyncio
    async def test_unsure_rows_are_kept_and_marked_in_the_preview_and_the_file(self, store: _Store):
        run = _run(file_count=1)
        rows = [
            {"item": "Laptop", "amount": 1450.0, RecordSchema.MATCH_FIELD: "yes"},
            {"item": "Docking station", "amount": 220.0, RecordSchema.MATCH_FIELD: "unsure"},
        ]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert table.columns[-1] == "Match"
        assert "| Docking station | 220.0 | unsure, please check |" in table.table
        assert "**Unsure:** 1 rows may not meet the condition" in table.summary
        assert [row[-1] for row in store.tables[0][3]] == ["unsure, please check", "yes"]

    @pytest.mark.asyncio
    async def test_without_unsure_rows_there_is_no_match_column(self, store: _Store):
        run = _run(file_count=1)
        rows = [{"item": "Laptop", "amount": 1450.0, RecordSchema.MATCH_FIELD: "yes"}]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert "Match" not in table.columns
        assert "yes" not in table.table
        assert store.tables[0][2] == ["Path", "File", "Item", "Amount"]

    @pytest.mark.asyncio
    async def test_the_marked_table_condenses_for_later_turns(self, store: _Store):
        run = _run(file_count=1)
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)

        assert ExtractedTableMarkup.condensed(table.table) == "[A table of 1 extracted rows was shown here.]"

    @pytest.mark.asyncio
    async def test_skipped_documents_are_listed_with_reasons_and_counted_apart_from_failures(self, store: _Store):
        run = _run(file_count=4, document_condition="only invoices from Hooli")
        results = [
            _result(run, "a.pdf", [{"item": "Rack", "amount": 1}], store),
            _result(run, "b.pdf", skipped_reason="Supplier: Initech AG"),
            _result(run, "c.pdf", failure_reason="boom"),
            _result(run, "d.pdf"),
        ]

        table = await ExtractionTable.assemble(run, results, T)

        assert (table.file_count, table.failed_count, table.skipped_count) == (4, 1, 1)
        assert "**Document condition:** only invoices from Hooli" in table.summary
        assert "**Skipped, not meeting the document condition:** 1 documents\n\n- b.pdf: Supplier: Initech AG" in (
            table.summary
        )
        assert "**No rows from:** d.pdf\n" in table.summary + "\n"
        assert "**Files that could not be extracted:**\n\n- c.pdf: boom" in table.summary

    @pytest.mark.asyncio
    async def test_a_long_skipped_list_says_how_many_more(self, store: _Store):
        run = _run(file_count=200, document_condition="only invoices from Hooli")
        reason = "Lieferant: Müller & Söhne AG, Zürich, " + "ü" * 150
        results = [_result(run, f"invoices/{index:03d}.pdf", skipped_reason=reason) for index in range(200)]

        table = await ExtractionTable.assemble(run, results, T)

        assert table.skipped_count == 200
        assert "**Skipped, not meeting the document condition:** 200 documents" in table.summary
        listed = table.summary.count(f": {reason}")
        assert 0 < listed < 200
        assert f"…and {200 - listed} more skipped documents, each named with its reason in the progress above." in (
            table.summary
        )

    @pytest.mark.asyncio
    async def test_an_unsure_document_shows_the_match_column_and_is_named(self, store: _Store):
        run = _run(file_count=2, document_condition="only invoices from Hooli")
        rows = [{"item": "Rack", "amount": 1.0, RecordSchema.MATCH_FIELD: RecordSchema.MATCH_UNSURE}]
        results = [
            _result(run, "a.pdf", rows, store, document_unsure=True),
            _result(run, "b.pdf", document_unsure=True),
        ]

        table = await ExtractionTable.assemble(run, results, T)

        assert table.columns[-1] == "Match"
        assert "| Rack | 1.0 | unsure, please check |" in table.table
        assert "**Unsure whether they meet the document condition, read and marked for checking:** a.pdf\n" in (
            table.summary + "\n"
        )
        assert "**No rows from:** b.pdf\n" in table.summary + "\n"

    @pytest.mark.asyncio
    async def test_an_amount_its_discount_contradicts_is_left_out_and_named(self, store: _Store):
        """An invoice printing only the amount after discount: the model filled it in twice."""
        run = ExtractionRun(extraction_id="x1", file_count=2, field_names=_DISCOUNT_FIELDS)
        misread = dict(zip(_DISCOUNT_FIELDS, ("Work", 145.08, 20.0, 145.08), strict=True))
        right = dict(zip(_DISCOUNT_FIELDS, ("Cluster", 653.87, 12.0, 575.41), strict=True))
        results = [_result(run, "a.pdf", [misread], store), _result(run, "b.pdf", [right], store)]

        table = await ExtractionTable.assemble(run, results, T)

        stored = {row[2]: row[3:] for row in store.tables[0][3]}
        assert stored == {"Work": [None, 20.0, 145.08], "Cluster": [653.87, 12.0, 575.41]}
        assert "the amount before discount in 1 rows." in table.summary
        assert "check the document before calling it an error: a.pdf (145.08 − 20 % ≠ 145.08)" in table.summary
        assert "b.pdf" not in table.summary
        assert table.sums == "**Sums over all 2 rows:** Discount percent 32 · Amount after discount 720.49"
        assert "twice, as Amount before discount" in RecordsToolResult.content(table)

    @pytest.mark.asyncio
    async def test_a_column_left_out_whole_is_neither_called_unfound_nor_offered(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=_DISCOUNT_FIELDS)
        rows = [dict(zip(_DISCOUNT_FIELDS, ("Work", 145.08, 20.0, 145.08), strict=True))]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert "No values found for" not in table.summary
        assert "145.08 − 20 % ≠ 145.08" in table.summary
        assert "stands in this table twice" not in RecordsToolResult.content(table)

    @pytest.mark.asyncio
    async def test_files_with_a_row_without_its_amount_are_named(self, store: _Store):
        """A page read without its amounts: the invoice's sum was far too low and nothing said so."""
        run = ExtractionRun(extraction_id="x1", file_count=2, field_names=_DISCOUNT_FIELDS)
        lost = [dict(zip(_DISCOUNT_FIELDS, (item, None, None, None), strict=True)) for item in ("Cluster", "Tokens")]
        read = [
            dict(zip(_DISCOUNT_FIELDS, row, strict=True))
            for row in (("Domain", 5.6, 0, 5.6), ("Standby", None, 13, 0.0))
        ]

        table = await ExtractionTable.assemble(
            run, [_result(run, "a.pdf", lost, store), _result(run, "b.pdf", read, store)], T
        )

        assert "**No amount after discount in 2 rows:**" in table.summary
        assert table.summary.count("a.pdf") == 1
        assert "b.pdf" not in table.summary

    @pytest.mark.asyncio
    async def test_a_table_without_any_amount_only_names_the_empty_columns(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=_DISCOUNT_FIELDS)
        rows = [dict(zip(_DISCOUNT_FIELDS, ("Work", None, 20, None), strict=True))]

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", rows, store)], T)

        assert "No amount after discount in" not in table.summary
        assert "No values found for" in table.summary

    @pytest.mark.asyncio
    async def test_many_contradictions_are_cut_and_counted(self, store: _Store):
        run = ExtractionRun(extraction_id="x1", file_count=1, field_names=_DISCOUNT_FIELDS)
        rows = [dict(zip(_DISCOUNT_FIELDS, (f"Work {i}", 100 + i, 20, 100 + i), strict=True)) for i in range(400)]

        table = await ExtractionTable.assemble(run, [_result(run, "ü" * 60 + ".pdf", rows, store)], T)

        listed = table.summary.count("≠")
        assert "in 400 rows" in table.summary
        assert 0 < listed < 30
        assert f"and {400 - listed} more" in table.summary

    @pytest.mark.asyncio
    async def test_the_failed_block_stands_before_the_notices(self, store: _Store):
        run = _run(file_count=1, notices=["A notice from the caller."])

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", failure_reason="boom")], T)

        assert table.summary.index("- a.pdf: boom") < table.summary.index("A notice from the caller.")

    @pytest.mark.asyncio
    async def test_without_a_condition_only_the_failed_block_moved(self, store: _Store):
        run = _run(file_count=3, criteria="path matches `invoices/**`", notices=["note"])
        results = [
            _result(run, "a.pdf", [{"item": "Rack", "amount": 1}], store),
            _result(run, "b.pdf", failure_reason="boom"),
            _result(run, "c.pdf"),
        ]

        table = await ExtractionTable.assemble(run, results, T)

        assert table.skipped_count == 0
        assert table.summary == (
            "**Files:** 3 · **Rows found:** 1 · **Files that failed:** 1\n\n"
            "**Selected:** path matches `invoices/**`\n\n"
            "**No rows from:** c.pdf\n\n"
            "**Files that could not be extracted:**\n\n- b.pdf: boom\n\n"
            "note"
        )

    @pytest.mark.asyncio
    async def test_the_period_line_follows_the_document_condition(self, store: _Store):
        counts = PathDateCounts(in_range=2, excluded=3, undated=1, excluded_examples=["2024/x.pdf", "2023/y.pdf"])
        run = _run(file_count=2, document_condition="only Hooli", period=_YEAR_2025, path_dates=counts)
        results = [_result(run, "a.pdf"), _result(run, "b.pdf", skipped_reason="Supplier: Initech AG")]

        table = await ExtractionTable.assemble(run, results, T)

        assert (
            f"**Document condition:** only Hooli; {_PERIOD_WORDS}\n\n"
            "**Period by path:** 2 documents dated in or across it · 3 left out, dated outside it · 1 without a date "
            "in their path\n\n"
            "**Left out by the date in their path:** 2024/x.pdf, 2023/y.pdf, and 1 more\n\n"
            "**Skipped, not meeting the document condition:**"
        ) in table.summary

    @pytest.mark.asyncio
    async def test_a_long_condition_is_cut_before_the_period(self, store: _Store):
        run = _run(file_count=1, document_condition="x" * 600, period=_YEAR_2025)

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf")], T)

        assert f"**Document condition:** {'x' * 499}…; {_PERIOD_WORDS}\n" in table.summary

    @pytest.mark.asyncio
    async def test_without_a_period_the_summary_has_no_period_line(self, store: _Store):
        run = _run(file_count=1, document_condition="only Hooli")

        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf")], T)

        assert "**Document condition:** only Hooli\n" in table.summary
        assert "dated" not in table.summary
        assert "Period by path" not in table.summary

    @pytest.mark.asyncio
    async def test_the_excluded_paths_are_listed_with_how_many_more(self, store: _Store):
        examples = [f"invoices/2024/{index}.pdf" for index in range(10)]
        counts = PathDateCounts(in_range=1, excluded=25, excluded_examples=examples)

        lines = ExtractionTable.path_date_lines(counts, T)

        assert lines[1] == f"**Left out by the date in their path:** {', '.join(examples)}, and 15 more"

    def test_listed_keeps_its_default_limit_and_count_for_existing_callers(self):
        paths = [f"invoices/{index:02d}.pdf" for index in range(40)]

        assert ExtractionTable._listed(paths[:2], T) == "invoices/00.pdf, invoices/01.pdf"
        assert ExtractionTable._listed(paths, T).endswith(", invoices/29.pdf, and 10 more")


def _request(path: str = "invoices/2025/a.pdf") -> DocumentExtractionRequestedEvent:
    return DocumentExtractionRequestedEvent(run=_run(file_count=1), document=_summary(path), record_schema=SCHEMA)


def _displayer() -> MagicMock:
    displayer = MagicMock(spec=EventDisplayer)
    displayer.display_thought = AsyncMock()
    displayer.topic_manager = SimpleNamespace(run_id="run")
    return displayer


def _thoughts(displayer: MagicMock) -> list[str]:
    return [call.args[0] for call in displayer.display_thought.await_args_list]


class _Thread:
    """The conversation's (or run's) context, in memory."""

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

    async def update(self, key: str, change: Any, default: Any = None) -> Any:
        self.values[key] = change(self.values.get(key, default))
        return self.values[key]


def _redis(done: int = 1) -> MagicMock:
    redis = MagicMock()
    redis.incr = AsyncMock(return_value=done)
    redis.expire = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    return redis


def _loaded(text: str) -> KnowledgeDocument:
    return KnowledgeDocument(
        summary=_summary("invoices/2025/a.pdf"), text=text, text_length=len(text), start=0, end=len(text)
    )


def _llm_config() -> MagicMock:
    llm_config = MagicMock()
    llm_config.cost_reporting_llm.return_value.__aenter__ = AsyncMock(return_value=MagicMock())
    llm_config.cost_reporting_llm.return_value.__aexit__ = AsyncMock(return_value=None)
    return llm_config


async def _extract_document(
    extracted: DocumentExtractionResult | AsyncMock,
    text: str = "text",
    config: TableConfig | None = None,
    displayer: MagicMock | None = None,
    request: DocumentExtractionRequestedEvent | None = None,
    done: int = 1,
) -> DocumentExtractedEvent:
    extract = extracted if isinstance(extracted, AsyncMock) else AsyncMock(return_value=extracted)
    with (
        patch(f"{EXTRACTION}.KnowledgeDocumentReader.load_document", AsyncMock(return_value=_loaded(text))),
        patch(f"{EXTRACTION}.RecordExtractor.extract", extract),
        patch.object(TableConfig, "extraction_llm", return_value=_llm_config()),
    ):
        return await DocumentRecordExtraction.extract(
            request or _request(), config or _config(), displayer or _displayer(), T, _redis(done), None
        )


def _provenance() -> RecordProvenance:
    return RecordProvenance.from_summary(_summary("invoices/2025/a.pdf"))


def _conditioned_request() -> DocumentExtractionRequestedEvent:
    run = _run(file_count=1, document_condition="only invoices from Hooli")
    return DocumentExtractionRequestedEvent(run=run, document=_summary("invoices/2025/a.pdf"), record_schema=SCHEMA)


def _skipped(reason: str = "Supplier: Initech AG") -> DocumentExtractionResult:
    return DocumentExtractionResult.skipped_by(_provenance(), DocumentMatch(verdict="no", reason=reason), 1)


class TestTableFilename:
    def test_the_period_and_the_one_document_type_name_the_file(self):
        run = _run(
            period=PathDateRange(start=date(2026, 10, 10), end=date(2026, 10, 20)),
            metadata_filter=DocumentMetadataFilter(types=[DocumentType.INVOICE]),
        )

        assert ExtractionTable.filename(run) == "invoice_2026-10-10_to_2026-10-20.csv"

    @pytest.mark.parametrize(
        ("start", "end", "expected"),
        [
            (date(2026, 10, 10), None, "table_from_2026-10-10.csv"),
            (None, date(2026, 10, 20), "table_until_2026-10-20.csv"),
            (date(2026, 10, 12), date(2026, 10, 12), "table_2026-10-12.csv"),
        ],
    )
    def test_an_open_or_single_day_period_says_so(self, start: date | None, end: date | None, expected: str):
        assert ExtractionTable.filename(_run(period=PathDateRange(start=start, end=end))) == expected

    def test_several_types_or_none_name_it_a_table(self):
        run = _run(
            period=_YEAR_2025,
            metadata_filter=DocumentMetadataFilter(types=[DocumentType.INVOICE, DocumentType.CREDIT_NOTE]),
        )

        assert ExtractionTable.filename(run) == "table_2025-01-01_to_2025-12-31.csv"

    def test_a_type_of_two_words_is_joined_by_a_dash(self):
        run = _run(period=_YEAR_2025, metadata_filter=DocumentMetadataFilter(types=[DocumentType.DELIVERY_NOTE]))

        assert ExtractionTable.filename(run) == "delivery-note_2025-01-01_to_2025-12-31.csv"

    def test_without_a_period_the_day_it_ran_names_it_never_the_extraction_id(self):
        name = ExtractionTable.filename(_run("6b190a3ac7c737f8f7a14223"), today=date(2026, 12, 9))

        assert name == "table_2026-12-09.csv"


class TestDocumentExtraction:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("issuer", "document_type", "set_aside", "named_in_text"),
        [
            ("Nordgast Betriebs GmbH", "receipt", False, True),
            ("Nordgast Betriebs GmbH", "receipt", True, False),
            ("Burgona Deutschland GmbH", "receipt", False, False),
            (None, "receipt", False, False),
            (None, None, False, False),
        ],
        ids=["kept for its text", "filter set aside", "recorded issuer", "no issuer recorded", "not classified"],
    )
    async def test_the_judge_learns_when_only_the_text_kept_the_document(
        self, store: _Store, issuer: str | None, document_type: str | None, set_aside: bool, named_in_text: bool
    ):
        run = _run(
            file_count=1,
            metadata_filter=DocumentMetadataFilter(
                types=[DocumentType.RECEIPT],
                conditions=[DocumentAttributeCondition(attribute=DocumentAttribute.ISSUER, contains="Burgona")],
            ),
            metadata=DocumentMetadataCounts(unknown=1, set_aside=set_aside),
        )
        document = _summary("receipts/a.pdf").model_copy(
            update={
                "document_type": document_type,
                "document_types": [document_type] if document_type else [],
                "document_attributes": {"document_issuer": issuer},
            }
        )
        extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 1))

        await _extract_document(
            extract, request=DocumentExtractionRequestedEvent(run=run, document=document, record_schema=SCHEMA)
        )

        assert extract.await_args.kwargs["named_in_text"] is named_in_text

    @pytest.mark.asyncio
    async def test_the_rows_are_stored_whole_and_the_event_carries_their_key_and_counts(self, store: _Store):
        rows = [
            {"item": "y" * 2000, "amount": 1.5, RecordSchema.MATCH_FIELD: "yes"},
            {"item": "Dock", "amount": 2.0, RecordSchema.MATCH_FIELD: "unsure"},
        ]
        request = _request()

        result = await _extract_document(DocumentExtractionResult.succeeded(_provenance(), rows, 1), request=request)

        store.put_rows.assert_awaited_once_with("x1", request.event_id, rows)
        assert result.rows_key == f"record-extraction/x1/rows/{request.event_id}.json"
        assert (result.row_count, result.unsure_count, result.failure_reason, result.partly_read) == (2, 1, None, False)
        assert store.stored_rows[result.rows_key][0]["item"] == "y" * 2000
        assert "rows" not in DocumentExtractedEvent.model_fields

    @pytest.mark.asyncio
    async def test_the_progress_shows_the_first_rows_a_document_yielded(self, store: _Store):
        rows = [{"item": "Rack", "amount": 1200}, {"item": "Cable", "amount": 20}, {"item": "Fan", "amount": 5}]
        displayer = _displayer()

        await _extract_document(DocumentExtractionResult.succeeded(_provenance(), rows, 1), displayer=displayer)

        assert _thoughts(displayer) == ["1 of 1 · invoices/2025/a.pdf: 3 rows — Rack, 1200; Cable, 20 …"]

    @pytest.mark.asyncio
    async def test_a_document_without_rows_stores_nothing(self, store: _Store):
        displayer = _displayer()

        result = await _extract_document(DocumentExtractionResult.succeeded(_provenance(), [], 1), displayer=displayer)

        store.put_rows.assert_not_awaited()
        assert (result.rows_key, result.row_count, result.failure_reason) == (None, 0, None)
        assert _thoughts(displayer) == ["1 of 1 · invoices/2025/a.pdf: 0 rows"]

    @pytest.mark.asyncio
    async def test_the_count_of_finished_documents_never_passes_the_total(self, store: _Store):
        displayer = _displayer()

        await _extract_document(DocumentExtractionResult.succeeded(_provenance(), [], 1), displayer=displayer, done=3)

        assert _thoughts(displayer)[0].startswith("1 of 1 ·")

    @pytest.mark.asyncio
    async def test_a_document_of_a_run_that_ended_is_not_read(self, store: _Store):
        displayer, redis, load = _displayer(), _redis(), AsyncMock()
        redis.get = AsyncMock(return_value=b"true")
        with patch(f"{EXTRACTION}.KnowledgeDocumentReader.load_document", load):
            result = await DocumentRecordExtraction.extract(_request(), _config(), displayer, T, redis, None)

        load.assert_not_awaited()
        assert result.failure_reason
        assert _thoughts(displayer) == [], "a stopped run must not push its caller's next deadline back"

    @pytest.mark.asyncio
    async def test_any_error_becomes_the_documents_failure(self, store: _Store):
        displayer = _displayer()
        with patch(f"{EXTRACTION}.KnowledgeDocumentReader.load_document", AsyncMock(side_effect=RuntimeError("down"))):
            result = await DocumentRecordExtraction.extract(_request(), _config(), displayer, T, _redis(), None)

        assert result.failure_reason == "RuntimeError: down"
        assert (result.rows_key, result.row_count) == (None, 0)
        store.put_rows.assert_not_awaited()
        assert _thoughts(displayer) == ["1 of 1 · invoices/2025/a.pdf: failed, RuntimeError: down"]

    @pytest.mark.asyncio
    async def test_a_failure_to_store_the_rows_is_the_documents_failure(self, store: _Store):
        store.put_rows.side_effect = OSError("bucket gone")

        result = await _extract_document(
            DocumentExtractionResult.succeeded(_provenance(), [{"item": "Rack", "amount": 1}], 1)
        )

        assert result.failure_reason == "OSError: bucket gone"

    @pytest.mark.asyncio
    async def test_a_model_that_could_not_extract_fails_the_document_with_its_reason(self, store: _Store):
        failed = DocumentExtractionResult.failed_with(_provenance(), "x" * 500, 3)

        result = await _extract_document(failed)

        assert result.failure_reason == "x" * 300
        store.put_rows.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_long_document_is_read_in_part_and_its_rows_say_so(self, store: _Store):
        extracted = DocumentExtractionResult.succeeded(
            _provenance(), [{"item": "Rack", "amount": 1.0}], 31, partial=True
        )
        extract = AsyncMock(return_value=extracted)
        displayer = _displayer()

        result = await _extract_document(
            extract, text="x" * 2000, config=_config(max_document_chars=1000), displayer=displayer
        )
        run = _run(file_count=1)
        table = await ExtractionTable.assemble(run, [result.model_copy(update={"run": run})], T)

        assert result.failure_reason is None
        assert result.partly_read
        assert extract.await_args.kwargs["max_windows"] == 12
        assert "a.pdf (partly read)" in table.table
        assert "**Partly read (rows may be missing):** invoices/2025/a.pdf" in table.summary
        assert "is long: reading only its relevant parts" in _thoughts(displayer)[0]

    @pytest.mark.asyncio
    async def test_a_long_document_read_whole_is_announced_when_it_starts(self, store: _Store):
        extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 4))
        displayer = _displayer()

        await _extract_document(extract, text="x" * 40_001, displayer=displayer)

        assert _thoughts(displayer)[0] == "Reading invoices/2025/a.pdf, a long document."
        assert extract.await_args.kwargs["max_windows"] is None

    @pytest.mark.asyncio
    async def test_a_short_document_is_not_announced(self, store: _Store):
        displayer = _displayer()

        await _extract_document(DocumentExtractionResult.succeeded(_provenance(), [], 1), displayer=displayer)

        assert len(_thoughts(displayer)) == 1

    @pytest.mark.asyncio
    async def test_a_document_still_being_read_says_so_at_intervals(self, store: _Store):
        async def slow(*args: Any, **kwargs: Any) -> DocumentExtractionResult:
            await asyncio.sleep(0.2)
            return DocumentExtractionResult.succeeded(_provenance(), [], 1)

        displayer = _displayer()
        quick = functools.partial(ReadingHeartbeat.around, interval_seconds=0.05)
        with patch.object(ReadingHeartbeat, "around", quick):
            await _extract_document(AsyncMock(side_effect=slow), displayer=displayer)

        still = [thought for thought in _thoughts(displayer) if thought.startswith("Still reading")]
        assert len(still) >= 2
        assert still[0] == "Still reading invoices/2025/a.pdf (1 min)."
        assert _thoughts(displayer)[-1] == "1 of 1 · invoices/2025/a.pdf: 0 rows"

    @pytest.mark.asyncio
    async def test_a_skipped_document_stores_no_rows_and_is_not_a_failure(self, store: _Store):
        result = await _extract_document(_skipped(), request=_conditioned_request())

        store.put_rows.assert_not_awaited()
        assert (result.rows_key, result.row_count, result.failure_reason) == (None, 0, None)
        assert result.skipped_reason == "Supplier: Initech AG"

    @pytest.mark.asyncio
    async def test_the_progress_names_a_skipped_document_with_its_reason(self, store: _Store):
        displayer = _displayer()

        await _extract_document(_skipped(), request=_conditioned_request(), displayer=displayer)

        assert _thoughts(displayer) == ["1 of 1 · invoices/2025/a.pdf: skipped, Supplier: Initech AG"]

    @pytest.mark.asyncio
    async def test_a_skip_without_a_reason_gets_the_default(self, store: _Store):
        result = await _extract_document(_skipped(reason=" \n "), request=_conditioned_request())

        assert result.skipped_reason == "does not meet the document condition"

    @pytest.mark.asyncio
    async def test_reasons_cannot_break_the_summary_list(self, store: _Store):
        skipped = await _extract_document(_skipped(reason="# Supplier:\n\n- Initech AG\n| x |"))
        failed = await _extract_document(DocumentExtractionResult.failed_with(_provenance(), "\n- boom\n\n## next", 1))
        emphasised = await _extract_document(_skipped(reason="**Supplier:** Initech AG"))

        assert skipped.skipped_reason == "Supplier: - Initech AG | x |"
        assert failed.failure_reason == "boom ## next"
        assert emphasised.skipped_reason == "**Supplier:** Initech AG"

    @pytest.mark.asyncio
    async def test_the_condition_is_passed_to_the_extractor(self, store: _Store):
        extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 1))

        await _extract_document(extract, request=_conditioned_request())

        assert extract.await_args.kwargs["document_condition"] == "only invoices from Hooli"

    @pytest.mark.asyncio
    async def test_an_unsure_documents_rows_are_marked_for_checking(self, store: _Store):
        unsure = DocumentMatch(verdict="unsure", reason="The excerpt names no supplier.")
        rows = [{"item": "Rack", "amount": 1.0}, {"item": "Cable", "amount": 2.0, RecordSchema.MATCH_FIELD: "yes"}]
        extracted = DocumentExtractionResult.succeeded(_provenance(), rows, 1, document_match=unsure)

        result = await _extract_document(extracted, request=_conditioned_request())

        assert result.document_unsure
        assert (result.row_count, result.unsure_count) == (2, 2)
        assert [row[RecordSchema.MATCH_FIELD] for row in store.stored_rows[result.rows_key]] == ["unsure", "unsure"]

    @pytest.mark.asyncio
    async def test_the_judge_reads_the_period_only_where_the_path_does_not_settle_it(self, store: _Store):
        run = _run(file_count=2, document_condition="only Hooli", period=_YEAR_2025)
        judged = {}
        for dated_by_path in (True, False):
            extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 1))
            request = DocumentExtractionRequestedEvent(
                run=run, document=_summary("invoices/a.pdf"), record_schema=SCHEMA, dated_by_path=dated_by_path
            )
            await _extract_document(extract, request=request)
            judged[dated_by_path] = extract.await_args.kwargs["document_condition"]

        assert judged == {True: "only Hooli", False: f"only Hooli; {_PERIOD_WORDS}"}

    @pytest.mark.asyncio
    async def test_without_a_period_the_judge_reads_the_run_condition_unchanged(self, store: _Store):
        extract = AsyncMock(return_value=DocumentExtractionResult.succeeded(_provenance(), [], 1))
        request = DocumentExtractionRequestedEvent(
            run=_run(file_count=1, document_condition="only Hooli"), document=_summary("x.pdf"), record_schema=SCHEMA
        )

        await _extract_document(extract, request=request)

        assert extract.await_args.kwargs["document_condition"] == "only Hooli"


class TestHeartbeat:
    @pytest.mark.asyncio
    async def test_the_heartbeat_counts_minutes_and_stops_with_its_body(self):
        said: list[int] = []

        async def say(minutes: int) -> None:
            said.append(minutes)

        async with ReadingHeartbeat.around(say, interval_seconds=0.02):
            await asyncio.sleep(0.11)
        count = len(said)
        await asyncio.sleep(0.06)

        assert count >= 3
        assert len(said) == count
        assert set(said) == {1}

    @pytest.mark.asyncio
    async def test_a_sign_of_life_that_cannot_be_shown_never_fails_the_reading(self):
        say = AsyncMock(side_effect=ConnectionError("NATS gone"))

        async with ReadingHeartbeat.around(say, interval_seconds=0.02):
            await asyncio.sleep(0.07)

        assert say.await_count >= 2

    @pytest.mark.asyncio
    async def test_a_body_shorter_than_the_interval_says_nothing(self):
        say = AsyncMock()

        async with ReadingHeartbeat.around(say, interval_seconds=1.0):
            await asyncio.sleep(0)

        say.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_body_that_raises_stops_the_heartbeat(self):
        say = AsyncMock()

        async def read() -> None:
            async with ReadingHeartbeat.around(say, interval_seconds=0.01):
                raise RuntimeError("model down")

        with pytest.raises(RuntimeError):
            await read()
        await asyncio.sleep(0.05)

        say.assert_not_awaited()


def _extract_request(**fields: Any) -> ExtractRecordsEvent:
    return ExtractRecordsEvent(selection=_selection(), fields="item, amount", collections=[FINANCE, LEGAL], **fields)


def _schema_llm() -> Any:
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=MagicMock())
    context.__aexit__ = AsyncMock(return_value=None)
    return context


async def _planned(
    selected: KnowledgeDocumentSelectionResult, selection: KnowledgeDocumentSelection
) -> list[DocumentExtractionRequestedEvent] | RecordsExtractedEvent:
    with (
        patch(f"{PLANNER}.KnowledgeDocumentSelector.resolve", AsyncMock(return_value=selected)),
        patch(f"{PLANNER}.RecordSchemaBuilder.build", AsyncMock(return_value=SCHEMA)),
        patch.object(LLMConfig, "get_model_info", return_value={}),
        patch.object(LLMConfig, "cost_reporting_llm", return_value=_schema_llm()),
    ):
        request = _extract_request().model_copy(update={"selection": selection})
        return await ExtractionPlanner.plan(request, _config(), _displayer(), T, _Thread(), None)


class TestPlanning:
    @pytest.mark.asyncio
    async def test_every_selected_document_is_requested_at_once(self):
        documents = [_summary("invoices/2025/a.pdf"), _summary("invoices/2025/b.pdf", LEGAL)]
        resolve = AsyncMock(return_value=KnowledgeDocumentSelectionResult(documents=documents))
        displayer = _displayer()
        with (
            patch(f"{PLANNER}.KnowledgeDocumentSelector.resolve", resolve),
            patch(f"{PLANNER}.RecordSchemaBuilder.build", AsyncMock(return_value=SCHEMA)),
            patch.object(LLMConfig, "get_model_info", return_value={}),
            patch.object(LLMConfig, "cost_reporting_llm", return_value=_schema_llm()),
        ):
            planned = await ExtractionPlanner.plan(
                _extract_request(instructions="only hardware", row_terms="Rack"),
                _config(),
                displayer,
                T,
                _Thread(),
                None,
            )

        assert resolve.await_args.args[2:4] == (1000, "invoices/**")
        assert [request.document.path for request in planned] == ["invoices/2025/a.pdf", "invoices/2025/b.pdf"]
        assert (planned[0].instructions, planned[0].row_terms, planned[0].record_schema) == (
            "only hardware",
            "Rack",
            SCHEMA,
        )
        run = planned[0].run
        assert (run.file_count, run.field_names, run.show_collection, run.cut_short, run.sample) == (
            2,
            ["item", "amount"],
            True,
            False,
            False,
        )
        assert run.collections == [FINANCE, LEGAL]
        displayer.display_thought.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_no_matching_document_answers_without_extracting(self):
        resolve = AsyncMock(return_value=KnowledgeDocumentSelectionResult(documents=[]))
        build = AsyncMock()
        with (
            patch(f"{PLANNER}.KnowledgeDocumentSelector.resolve", resolve),
            patch(f"{PLANNER}.RecordSchemaBuilder.build", build),
        ):
            answer = await ExtractionPlanner.plan(
                _extract_request(tool_call_id="c1", notices=["note"]), _config(), _displayer(), T, _Thread(), None
            )

        assert isinstance(answer, RecordsExtractedEvent)
        assert answer.tool_call_id == "c1"
        assert answer.summary == "No document matches the selection, so nothing was extracted.\n\nnote"
        build.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_a_problem_the_user_can_act_on_answers_instead_of_failing_the_run(self):
        resolve = AsyncMock(side_effect=ValueError("glob is empty"))
        with patch(f"{PLANNER}.KnowledgeDocumentSelector.resolve", resolve):
            answer = await ExtractionPlanner.plan(_extract_request(), _config(), _displayer(), T, _Thread(), None)

        assert answer.summary.startswith("The table could not be extracted: glob is empty")

    @pytest.mark.asyncio
    async def test_a_schema_the_model_could_not_design_answers_instead_of_failing_the_run(self):
        documents = [_summary("invoices/2025/a.pdf")]
        with (
            patch(
                f"{PLANNER}.KnowledgeDocumentSelector.resolve",
                AsyncMock(return_value=KnowledgeDocumentSelectionResult(documents=documents)),
            ),
            patch(f"{PLANNER}.RecordSchemaBuilder.build", AsyncMock(side_effect=ValueError("no columns"))),
            patch.object(LLMConfig, "get_model_info", return_value={}),
            patch.object(LLMConfig, "cost_reporting_llm", return_value=_schema_llm()),
        ):
            answer = await ExtractionPlanner.plan(_extract_request(), _config(), _displayer(), T, _Thread(), None)

        assert answer.summary.startswith("The table could not be extracted: no columns")

    @pytest.mark.asyncio
    async def test_the_document_condition_rides_on_every_documents_run(self):
        documents = [_summary("invoices/2025/a.pdf"), _summary("invoices/2025/b.pdf")]
        with (
            patch(
                f"{PLANNER}.KnowledgeDocumentSelector.resolve",
                AsyncMock(return_value=KnowledgeDocumentSelectionResult(documents=documents)),
            ),
            patch(f"{PLANNER}.RecordSchemaBuilder.build", AsyncMock(return_value=SCHEMA)),
            patch.object(LLMConfig, "get_model_info", return_value={}),
            patch.object(LLMConfig, "cost_reporting_llm", return_value=_schema_llm()),
        ):
            planned = await ExtractionPlanner.plan(
                _extract_request(document_condition="only invoices from Hooli"),
                _config(),
                _displayer(),
                T,
                _Thread(),
                None,
            )

        assert [request.run.document_condition for request in planned] == ["only invoices from Hooli"] * 2

    def test_the_semantic_query_includes_the_document_condition(self):
        request = _extract_request(document_terms="Hooli", document_condition="from Q1 2026", instructions="hardware")

        assert ExtractionPlanner._semantic_query(request, _config(), T) == "Hooli from Q1 2026 hardware item, amount"

    def test_the_semantic_query_includes_the_period(self):
        request = _extract_request(document_condition="from Hooli").model_copy(update={"selection": _dated_selection()})

        assert ExtractionPlanner._semantic_query(request, _config(), T) == f"from Hooli; {_PERIOD_WORDS} item, amount"

    @pytest.mark.asyncio
    async def test_a_document_dated_wholly_in_the_period_is_not_judged_on_it(self):
        documents = [_summary("invoices/2025/a.pdf"), _summary("invoices/b.pdf"), _summary("x/2024-12_2025-01.pdf")]

        planned = await _planned(KnowledgeDocumentSelectionResult(documents=documents), _dated_selection())

        assert [request.dated_by_path for request in planned] == [True, False, False]

    @pytest.mark.asyncio
    async def test_the_path_date_counts_and_period_ride_on_the_run(self):
        counts = PathDateCounts(in_range=1, excluded=4, undated=0, excluded_examples=["invoices/2024/c.pdf"])
        selected = KnowledgeDocumentSelectionResult(documents=[_summary("invoices/2025/a.pdf")], path_dates=counts)

        planned = await _planned(selected, _dated_selection())

        assert (planned[0].run.period, planned[0].run.path_dates) == (_YEAR_2025, counts)

    @pytest.mark.asyncio
    async def test_a_period_that_leaves_out_every_document_says_how_many_which_and_which_years(self):
        counts = PathDateCounts(excluded=2, outside_years=[2023, 2024], excluded_examples=["2023/a.pdf", "2024/b.pdf"])

        answer = await _planned(KnowledgeDocumentSelectionResult(documents=[], path_dates=counts), _dated_selection())

        assert isinstance(answer, RecordsExtractedEvent)
        assert answer.summary == (
            "No document matches the selection, so nothing was extracted.\n\n"
            "**Period by path:** 0 documents dated in or across it · 2 left out, dated outside it · 0 without a date "
            "in their path\n\n"
            "**Left out by the date in their path:** 2023/a.pdf, 2024/b.pdf\n\n"
            "The paths left out are dated in: 2023, 2024."
        )

    @pytest.mark.asyncio
    @pytest.mark.parametrize("counts", [None, PathDateCounts()])
    async def test_nothing_selected_without_path_dates_has_no_period_line(self, counts: PathDateCounts | None):
        answer = await _planned(KnowledgeDocumentSelectionResult(documents=[], path_dates=counts), _dated_selection())

        assert answer.summary == "No document matches the selection, so nothing was extracted."

    @pytest.mark.asyncio
    async def test_without_a_period_the_run_is_as_before(self):
        documents = [_summary("invoices/2025/a.pdf")]

        planned = await _planned(KnowledgeDocumentSelectionResult(documents=documents), _selection())

        assert (planned[0].run.period, planned[0].run.path_dates, planned[0].dated_by_path) == (None, None, False)

    def test_a_stored_profile_with_the_removed_limits_still_validates(self):
        config = RecordExtractionConfig.model_validate(
            {"max_files": 5, "minutes_per_turn": 3, "max_rows": 20, "max_documents_total": 300}
        )

        assert config.max_documents_total == 300
        assert not {"max_files", "minutes_per_turn", "max_rows"} & set(config.model_dump())


class LoopTableConfig(ToolLoopFields, RecordExtractionFields, AgentConfig):
    pass


def _kept_in(
    thread: "_Thread | None" = None, t: AgentLocaleHandler = T, disabled: list[str] | None = None
) -> dict[str, Any]:
    """Where the extraction step keeps a table for the aggregation tool: the thread, the profile and its locale."""
    loop = ToolLoopConfig(disable_tools=bool(disabled), disabled_tools=disabled or [])
    config = LoopTableConfig(**_config().model_dump(), tool_loop=loop)
    return {"thread": thread or _Thread(), "agent_config": config, "t": t}


def _decided(*call_ids: str) -> ToolCallsDecidedEvent:
    state = ToolLoopState(messages=[], mode=ToolLoopMode.ANSWER)
    return ToolCallsDecidedEvent(state=state, tool_call_ids=list(call_ids))


def _scope() -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="F")]
    )


AS_UNDERSTOOD = json.dumps(
    {key: {"type": "option", "option_index": 0} for key in ("where", "documents", "rows", "columns")}
)


def _read(
    *locations: RequestedLocation,
    fields: str = "item, amount",
    instructions: str | None = None,
    row_terms: str | None = None,
    document_terms: str | None = None,
    **parts: Any,
) -> ExtractionRequestAnswer:
    """A request as the shared reading step reads it."""
    return ExtractionRequestAnswer(
        is_table_request=True,
        confirms_sample=False,
        locations=list(locations),
        fields=fields,
        instructions=instructions,
        calculation=None,
        document_kind=None,
        row_terms=row_terms,
        document_terms=document_terms,
        **parts,
    )


INVOICES = RequestedLocation(collection=None, path_glob="invoices/**", path_regex=None)
INVOICES_2025 = RequestedLocation(collection=None, path_glob="invoices/2025/**", path_regex=None)
PERIOD_2025 = {"period_start": "2025-01-01", "period_end": "2025-12-31"}
PERIOD_Q1_2025 = {"period_start": "2025-01-01", "period_end": "2025-03-31"}
PERIOD_2024 = {"period_start": "2024-01-01", "period_end": "2024-12-31"}
WHOLE = "swiss_ai_hub.agent.capabilities.record_extraction.whole_scope_request"
REQUEST = "Collection Finance: invoices, only hardware; columns: item, amount"
FOLDER_REQUEST = "invoices in invoices/2025 dated 2025; columns: item, amount"


async def _tool_call(
    reading: ExtractionRequestAnswer | dict[str, Any] | None,
    run_context: _Thread,
    call_id: str = "c1",
    answer: str | None = AS_UNDERSTOOD,
    listing: KnowledgeDocumentListing | None = None,
    asks: bool = True,
    ask: AsyncMock | None = None,
    reread: ExtractionRequestAnswer | None = None,
    said: tuple[str, ...] = ("Totals of our invoices",),
    request: str = REQUEST,
    scope: KnowledgeDocumentRunScope | None = None,
    **settings: Any,
) -> Any:
    """The tool step with a request the reading step reads as `reading` (a dict is passed as the call's own
    arguments), and, when it asks the request form, the form's answer step with the given answer; `asks` is the
    profile's switch, on by default as most of these tests are about the form. `reread` is how the model reads the
    request once more after a correction, `said` what the user wrote, turn by turn, and `request` the model's words."""
    arguments = reading if isinstance(reading, dict) else {"request": request}
    config = _config(confirm_request=asks, **settings)
    ask = ask or AsyncMock(side_effect=[None if isinstance(reading, dict) else reading, reread])
    call = ToolCallApprovedEvent(tool_call_id=call_id, name="extract_records", arguments=arguments, kind="capability")
    listing = listing or KnowledgeDocumentListing.from_summaries(
        [_summary("invoices/2025/a.pdf"), _summary("invoices/2025/b.pdf"), _summary("invoices/2024/c.pdf")]
    )
    with (
        patch(SCOPE_OF, return_value=scope or _scope()),
        patch(f"{WHOLE}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
        patch(f"{WHOLE}.ExtractionRequestReading.ask", ask),
    ):
        result = await RecordExtraction.extract_tool_call_step(
            MagicMock(),
            call=call,
            request=RunToolLoopEvent(history=[ChatMessage(role=MessageRole.USER, content=turn) for turn in said]),
            tool=config,
            displayer=MagicMock(),
            t=T,
            run_context=run_context,
        )
        if isinstance(result, ExtractionCallFormRequestEvent) and answer is not None:
            response = ExtractionCallFormResponseEvent(response=answer, request_event=result)
            return await RecordExtraction.answer_extraction_form_step(
                MagicMock(),
                response=response,
                config=config,
                displayer=MagicMock(),
                t=T,
                run_context=run_context,
            )
    return result


def _dialog(**answers: str | int) -> str:
    """The dialog's answers: a number chooses that option, a text is written instead of choosing."""
    return json.dumps(
        {
            key: {"type": "option", "option_index": value}
            if isinstance(value, int)
            else {"type": "other", "text": value}
            for key, value in answers.items()
        }
    )


class DocumentToolsAgent(Agent):
    tools = ToolLoop.over(KnowledgeDocumentTools, RecordSelectionTools)


async def _document_tool(name: str, arguments: dict[str, Any], run_context: _Thread) -> str:
    """A document tool the model calls in the same run, as the loop runs it."""
    listing = KnowledgeDocumentListing.from_summaries([_summary(path) for path in INVOICE_PATHS])
    config = _kept_in()["agent_config"]
    with (
        patch(f"{SELECTION_TOOLS}.KnowledgeDocumentScope.for_tool", AsyncMock(return_value=_scope())),
        patch(f"{SELECTOR}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        result = await ToolLoop.run_function_step(
            DocumentToolsAgent(),
            call=ToolCallApprovedEvent(tool_call_id="t1", name=name, arguments=arguments, kind="function"),
            request=RunToolLoopEvent(history=[ChatMessage(role=MessageRole.USER, content="invoice totals")]),
            agent_config=config,
            loop=config,
            displayer=MagicMock(spec=EventDisplayer),
            t=T,
            topic=MagicMock(spec=AgentInstanceTopic),
            run_context=run_context,
        )
    assert not result.is_error, result.content
    return result.content


async def _extracted_summary(
    request: ExtractRecordsEvent, listing: KnowledgeDocumentListing, run_context: "_Thread | None" = None
) -> str:
    """The tool result the model reads for an extraction that finds no document, planned over a real selection."""
    with patch(f"{SELECTOR}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)):
        extracted = await ExtractionPlanner.plan(request, _config(), _displayer(), T, _Thread(), None)
    assert isinstance(extracted, RecordsExtractedEvent)
    result = await RecordExtraction.extract_tool_result_step(
        MagicMock(),
        extracted=extracted,
        decided=_decided("c1"),
        run_context=run_context or _Thread(),
        **_kept_in(),
    )
    return result.content


async def _table_result(run_context: _Thread, call_id: str = "c1") -> str:
    """What the model reads back once the call's extraction gave a table."""
    extracted = RecordsExtractedEvent(
        extraction_id="x", summary="s", table="| a |", row_count=1, total_row_count=1, tool_call_id=call_id
    )
    result = await RecordExtraction.extract_tool_result_step(
        MagicMock(), extracted=extracted, decided=_decided(call_id), run_context=run_context, **_kept_in()
    )
    return result.content


def _two_collections() -> KnowledgeDocumentListing:
    return KnowledgeDocumentListing.from_summaries(
        [_summary("invoices/2025/a.pdf"), _summary("2024/b.pdf"), _summary("msa.pdf", LEGAL)]
    )


class TestAsATool:
    @pytest.mark.asyncio
    async def test_a_chosen_extraction_runs_over_the_collections_of_the_run(self):
        reading = _read(INVOICES, instructions="hardware", row_terms="Laptop|Rack", document_terms="Hooli")

        request = await _tool_call(reading, _Thread())

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.tool_call_id, request.collections, request.instructions) == ("c1", [FINANCE], "hardware")
        assert (request.row_terms, request.document_terms, request.confirmed) == ("Laptop|Rack", "Hooli", False)

    def test_an_answered_form_stays_within_the_profiles_condition_and_keeps_the_users_rows(self):
        profile = ProfileCondition(document_condition="from Hooli", rows="only hardware")
        understood = _read(INVOICES, instructions="as read").model_copy(update={"profile_condition": profile})
        answered = understood.model_copy(update={"instructions": "above CHF 100"})
        call = ToolCallApprovedEvent(tool_call_id="c1", name="extract_records", arguments={}, kind="function")
        listing = KnowledgeDocumentListing.from_summaries([_summary("invoices/2025/a.pdf")])

        request = ExtractionCallReading.extraction(call, answered, _scope(), listing, T)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.document_condition == "from Hooli"
        assert "above CHF 100" in (request.instructions or "")
        assert "only hardware" in (request.instructions or "")
        assert "as read" not in (request.instructions or "")

    @pytest.mark.asyncio
    async def test_the_request_is_read_alone_by_the_shared_reading_step(self):
        ask = AsyncMock(return_value=_read(INVOICES))

        await _tool_call(None, _Thread(), answer=None, asks=False, ask=ask)

        history, _scope_read, _facets, instructions, awaiting = ask.await_args.args[:5]
        assert [(message.role, message.content) for message in history] == [(MessageRole.USER, REQUEST)]
        assert (instructions, awaiting) == (None, False)

    @pytest.mark.asyncio
    async def test_without_the_switch_a_new_extraction_runs_as_read_without_a_form(self):
        request = await _tool_call(_read(INVOICES), _Thread(), answer=None, asks=False)

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.tool_call_id, request.fields, request.collections) == ("c1", "item, amount", [FINANCE])
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/**")]
        assert request.notices[0].startswith("**Request as understood:**\n- **Collections:** F")

    @pytest.mark.asyncio
    async def test_the_period_types_and_document_condition_are_read_from_the_words(self):
        reading = _read(
            document_condition="from Hooli",
            period_start="2025-01-01",
            period_end="2025-12-31",
            document_types=[DocumentType.INVOICE],
        )

        request = await _tool_call(reading, _Thread(), answer=None, asks=False)

        assert request.selection.path_date_range == PathDateRange(start=date(2025, 1, 1), end=date(2025, 12, 31))
        assert request.selection.metadata_filter.types == [DocumentType.INVOICE]
        assert request.document_condition == "from Hooli"

    @pytest.mark.asyncio
    async def test_a_year_folder_only_the_model_wrote_is_widened(self):
        request = await _tool_call(
            _read(INVOICES_2025, **PERIOD_2025),
            _Thread(),
            asks=False,
            said=("invoice totals 2025",),
            request=FOLDER_REQUEST,
        )

        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria(path_glob="invoices/**")], path_date_range=_YEAR_2025
        )

    @pytest.mark.parametrize(
        "said",
        [("totals of invoices/2025",), ("list the files in invoices/2025", "now their totals")],
        ids=["this-turn", "earlier-turn"],
    )
    @pytest.mark.asyncio
    async def test_a_year_folder_the_user_wrote_as_a_path_stays(self, said: tuple[str, ...]):
        request = await _tool_call(_read(INVOICES_2025, **PERIOD_2025), _Thread(), asks=False, said=said)

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]

    @pytest.mark.asyncio
    async def test_a_type_only_the_models_request_names_is_kept(self):
        """The request must be complete on its own, so its words name the type when the user's follow-up does not."""
        reading = _read(document_types=[DocumentType.INVOICE])

        request = await _tool_call(reading, _Thread(), asks=False, said=("and now their totals",))

        assert request.selection.metadata_filter.types == [DocumentType.INVOICE]

    @pytest.mark.asyncio
    async def test_the_form_shows_the_period_in_words_and_yes_keeps_it(self):
        reading = _read(INVOICES, document_condition="from Hooli", **PERIOD_2025)

        form = await _tool_call(reading, _Thread(), answer=None)
        request = await _tool_call(reading, _Thread(), answer="yes")

        assert f"- **Document Condition:** from Hooli; {_PERIOD_WORDS}" in form.question
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/**")]
        assert request.selection.path_date_range == _YEAR_2025
        assert request.document_condition == "from Hooli"
        assert _PERIOD_WORDS in request.notices[0]

    @pytest.mark.asyncio
    async def test_an_unreadable_request_goes_back_to_the_model(self):
        result = await _tool_call(None, _Thread(), asks=False, ask=AsyncMock(return_value=None))

        assert isinstance(result, ToolResultEvent)
        assert "could not be read as a table request" in result.content

    @pytest.mark.asyncio
    async def test_a_request_that_is_no_table_request_goes_back_to_the_model(self):
        reading = _read().model_copy(update={"is_table_request": False})

        result = await _tool_call(reading, _Thread(), asks=False)

        assert "could not be read as a table request" in result.content

    @pytest.mark.asyncio
    async def test_a_request_without_columns_goes_back_to_the_model(self):
        result = await _tool_call(_read(fields=" "), _Thread(), asks=False)

        assert isinstance(result, ToolResultEvent)
        assert "names no columns" in result.content

    @pytest.mark.asyncio
    async def test_a_place_that_holds_nothing_goes_back_to_the_model(self):
        place = RequestedLocation(collection=None, path_glob="contracts/**", path_regex=None)

        result = await _tool_call(_read(place), _Thread(), asks=False)

        assert isinstance(result, ToolResultEvent)
        assert "`contracts/**`" in result.content

    @pytest.mark.asyncio
    async def test_a_run_another_agent_asked_never_shows_the_form_even_with_the_switch_on(self):
        run_context = _Thread()
        await run_context.set("delegated_by", {"tool_call_id": "caller-call"})

        request = await _tool_call(_read(INVOICES), run_context, answer=None)

        assert isinstance(request, ExtractRecordsEvent)

    @pytest.mark.asyncio
    async def test_invalid_arguments_go_back_to_the_model(self):
        result = await _tool_call({"request": "x", "confirm_sample": "maybe"}, _Thread())

        assert result.is_error
        assert "Invalid arguments" in result.content

    @pytest.mark.asyncio
    async def test_a_new_extraction_without_a_request_goes_back_to_the_model(self):
        result = await _tool_call({"request": " "}, _Thread())

        assert result.is_error
        assert "needs the request in words" in result.content

    @pytest.mark.parametrize("flag", [True, "true"])
    @pytest.mark.asyncio
    async def test_confirming_a_sample_needs_no_selection_and_runs_over_the_runs_collections(self, flag: Any):
        request = await _tool_call({"confirm_sample": flag}, _Thread())

        assert isinstance(request, ExtractRecordsEvent)
        assert (request.confirmed, request.selection, request.collections) == (True, None, [FINANCE])
        assert request.tool_call_id == "c1"

    @pytest.mark.asyncio
    async def test_a_new_extraction_is_asked_back_in_the_request_form_before_it_runs(self):
        reading = _read(INVOICES_2025, fields="number, date", instructions="2018")

        form = await _tool_call(reading, _Thread(), answer=None)

        assert isinstance(form, ExtractionCallFormRequestEvent)
        assert form.hitl_type == "chat"
        assert [question.header for question in form.questions] == [
            "Location",
            "Document Condition",
            "Filter Condition",
            "Values to extract",
        ]
        where, documents, rows, columns = form.questions
        assert [(option.label, option.description) for option in where.options][0] == (
            "As understood",
            "invoices/2025/**",
        )
        assert where.question.endswith("Folders: invoices/2025 (2), invoices/2024 (1)")
        assert [option.label for option in documents.options] == ["Every document"]
        assert [option.label for option in rows.options] == ["As understood", "Every row"]
        assert [option.label for option in columns.options] == ["As understood"]
        assert "- **Filter Condition:** 2018" in form.question

    @pytest.mark.asyncio
    async def test_what_the_user_writes_is_read_once_more_and_replaces_the_part(self):
        ask = AsyncMock(
            side_effect=[
                _read(INVOICES, fields="number", instructions="hardware"),
                _read(INVOICES_2025, fields="number, gross total", instructions="only invoices above CHF 100"),
            ]
        )
        answer = _dialog(
            where="invoices/2025", documents=0, rows="only invoices above CHF 100", columns="number, gross total"
        )

        request = await _tool_call(None, _Thread(), answer=answer, ask=ask)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")]
        assert (request.instructions, request.fields, request.tool_call_id) == (
            "only invoices above CHF 100",
            "number, gross total",
            "c1",
        )
        first, form, correction = ask.await_args.args[0]
        assert (first.content, form.role) == (REQUEST, MessageRole.ASSISTANT)
        assert "please confirm what I understood" in form.content
        assert "**Location:** invoices/2025" in correction.content.splitlines()
        assert "**Values to extract:** number, gross total" in correction.content.splitlines()

    @pytest.mark.parametrize("answer", [_dialog(where=0, documents=1, rows=0, columns=0), "every document"])
    @pytest.mark.asyncio
    async def test_every_document_drops_the_period_the_condition_the_types_and_the_values(self, answer: str):
        attribute = DocumentAttributeCondition(attribute="document_parties", contains="Hooli")
        reading = _read(
            document_condition="from Hooli",
            document_types=[DocumentType.INVOICE],
            attribute_conditions=[attribute],
            **PERIOD_2025,
        )
        typed = answer if answer.startswith("{") else f"Document Condition: {answer}"

        request = await _tool_call(reading, _Thread(), answer=typed, reread=reading)

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection == KnowledgeDocumentSelection(any_of=[KnowledgeDocumentCriteria()])
        assert request.document_condition is None
        assert _PERIOD_WORDS not in request.notices[0]

    @pytest.mark.parametrize("answer", [_dialog(documents="dated 2024"), "Document Condition: dated 2024"])
    @pytest.mark.asyncio
    async def test_another_period_replaces_the_one_understood_without_a_second_form(self, answer: str):
        request = await _tool_call(
            _read(INVOICES, **PERIOD_2025), _Thread(), answer=answer, reread=_read(INVOICES, **PERIOD_2024)
        )

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection.path_date_range == PathDateRange(start=date(2024, 1, 1), end=date(2024, 12, 31))
        assert "dated between 2024-01-01 and 2024-12-31" in request.notices[0]

    @pytest.mark.parametrize(
        ("answer", "glob"),
        [
            (_dialog(where=0, rows="only hardware"), "invoices/**"),
            ("only hardware", "invoices/**"),
            ("only hardware in invoices/2025", "invoices/2025/**"),
            (_dialog(where="the 2025 folder"), "invoices/2025/**"),
        ],
        ids=["dialog-kept-the-location", "typed", "typed-as-a-path", "location-written-in-the-dialog"],
    )
    @pytest.mark.asyncio
    async def test_a_year_folder_the_second_reading_brings_back_stays_only_when_the_user_wrote_it(
        self, answer: str, glob: str
    ):
        """The conversation the second reading sees holds the calling model's request, whose folder is not the
        user's; the KEA's holds the user's own words."""
        request = await _tool_call(
            _read(INVOICES_2025, **PERIOD_2025),
            _Thread(),
            answer=answer,
            reread=_read(INVOICES_2025, instructions="only hardware", **PERIOD_2025),
            said=("invoice totals 2025",),
            request=FOLDER_REQUEST,
        )

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob=glob)]

    @pytest.mark.parametrize(
        ("answer", "period", "said", "glob"),
        [
            ("Document Condition: dated 2024", PERIOD_2024, "invoice totals 2025", "invoices/**"),
            (_dialog(where=0, documents="dated 2024"), PERIOD_2024, "invoice totals 2025", "invoices/**"),
            ("Document Condition: Every document", {}, "invoice totals 2025", "invoices/**"),
            ("Document Condition: Every document", PERIOD_2025, "invoice totals 2025", "invoices/**"),
            ("Document Condition: Every document", {}, "totals of invoices/2025", "invoices/2025/**"),
        ],
        ids=["typed-2024", "dialog-2024", "typed-every", "typed-every-period-kept", "folder-the-user-wrote"],
    )
    @pytest.mark.asyncio
    async def test_a_folder_of_the_period_the_correction_replaces_or_drops_goes_with_it(
        self, answer: str, period: dict[str, str], said: str, glob: str
    ):
        """Next to 2024 the model's 2025 folder matched nothing, and next to no period it silently read 2025 only."""
        request = await _tool_call(
            _read(INVOICES_2025, **PERIOD_2025),
            _Thread(),
            answer=answer,
            reread=_read(INVOICES_2025, **period),
            said=(said,),
            request=FOLDER_REQUEST,
        )

        assert request.selection.any_of == [KnowledgeDocumentCriteria(path_glob=glob)]

    @pytest.mark.parametrize("understood", [{}, PERIOD_Q1_2025], ids=["no-period", "a-quarter"])
    @pytest.mark.parametrize(
        "answer",
        ["Document Condition: dated 2025", _dialog(where=0, documents="dated 2025", rows=0, columns=0)],
        ids=["typed", "dialog"],
    )
    @pytest.mark.asyncio
    async def test_a_folder_of_a_period_the_correction_adds_goes_when_only_the_models_request_names_it(
        self, answer: str, understood: dict[str, str]
    ):
        """The period understood before the form does not cover the folder, so only the second reading's own period can
        widen it; the dialog's correction repeats the Location as understood, which is not the user's writing."""
        request = await _tool_call(
            _read(INVOICES_2025, **understood),
            _Thread(),
            answer=answer,
            reread=_read(INVOICES_2025, **PERIOD_2025),
            said=("invoice totals",),
            request="invoices in invoices/2025; columns: item, amount",
        )

        assert request.selection == KnowledgeDocumentSelection(
            any_of=[KnowledgeDocumentCriteria(path_glob="invoices/**")], path_date_range=_YEAR_2025
        )

    @pytest.mark.asyncio
    async def test_a_folder_that_contradicts_the_period_reads_nothing_and_the_model_is_told_why(self):
        run_context = _Thread()
        folder = RequestedLocation(collection=None, path_glob="invoices/2024/**", path_regex=None)
        listing = KnowledgeDocumentListing.from_summaries(
            [_summary("invoices/2025/a.pdf"), _summary("invoices/2024/c.pdf"), _summary("invoices/2024/d.pdf")]
        )

        request = await _tool_call(
            _read(INVOICES, **PERIOD_2025),
            run_context,
            answer=_dialog(where="invoices/2024"),
            reread=_read(folder, **PERIOD_2025),
            listing=listing,
        )
        content = await _extracted_summary(request, listing, run_context)

        assert "No document matches the selection" in content
        assert content.endswith(f"{CHANGED_IN_FORM} {NO_TABLE_FOR_THE_CHANGE}")
        assert "2 left out, dated outside it" in content
        assert "invoices/2024/c.pdf" in content
        assert "invoices/2024/d.pdf" in content
        assert "The paths left out are dated in: 2024" in content
        assert f"**Document Condition:** {_PERIOD_WORDS}" in content

    @pytest.mark.parametrize(
        ("answer", "changed"),
        [
            ("Document Condition: dated 2024", True),
            (_dialog(where=0, documents="dated 2024", rows=0, columns=0), True),
            (_dialog(where=0, documents=1, rows=0, columns=0), True),
            ("yes", False),
            (AS_UNDERSTOOD, False),
        ],
        ids=["typed", "written-in-the-dialog", "dropped", "yes", "as-understood"],
    )
    @pytest.mark.asyncio
    async def test_the_model_is_told_only_when_the_user_changed_its_request_in_the_form(
        self, answer: str, changed: bool
    ):
        """Not told, it answers about the request it had passed."""
        run_context = _Thread()

        request = await _tool_call(
            _read(INVOICES, **PERIOD_2025), run_context, answer=answer, reread=_read(INVOICES, **PERIOD_2024)
        )
        content = await _table_result(run_context)

        assert isinstance(request, ExtractRecordsEvent)
        assert (CHANGED_IN_FORM in content) is changed
        assert NO_TABLE_FOR_THE_CHANGE not in content
        assert CHANGED_IN_FORM not in await _table_result(run_context, "c2")

    @pytest.mark.asyncio
    async def test_a_call_without_a_form_says_nothing_of_a_change(self):
        run_context = _Thread()

        await _tool_call(_read(INVOICES), run_context, asks=False)

        assert CHANGED_IN_FORM not in await _table_result(run_context)

    @pytest.mark.parametrize(
        ("answer", "typed", "documents"),
        [
            (
                "dated 2024, and give me the total per supplier",
                'I wrote in the form: "dated 2024, and give me the total per supplier". ',
                "dated between 2024-01-01 and 2024-12-31",
            ),
            (
                _dialog(where=0, documents="dated 2024"),
                'I wrote in the form: "dated 2024". ',
                "dated between 2024-01-01 and 2024-12-31",
            ),
            (_dialog(where=0, documents=1, rows=0, columns=0), "", "every document at the location"),
        ],
        ids=["typed", "written-in-the-dialog", "dropped"],
    )
    @pytest.mark.asyncio
    async def test_a_changed_table_is_noted_with_all_the_user_typed_and_nothing_about_the_rest(
        self, answer: str, typed: str, documents: str
    ):
        """The four parts hold no wish such as a total, so what was typed is quoted whole."""
        run_context = _Thread()

        await _tool_call(
            _read(INVOICES, **PERIOD_2025), run_context, answer=answer, reread=_read(INVOICES, **PERIOD_2024)
        )

        noted = await RequestChanges.noted(run_context)
        assert {call_id: change.text for call_id, change in noted.items()} == {
            "c1": f'(I changed one table in the request form. Instead of "{REQUEST}" I now want this table:\n'
            "- **Location:** invoices/**\n"
            f"- **Document Condition:** {documents}\n"
            "- **Filter Condition:** every row\n"
            "- **Values to extract:** item, amount\n"
            f"{typed}I no longer want the table as it was before. Everything else I asked for stays as it is.)"
        }

    @pytest.mark.asyncio
    async def test_two_tables_changed_in_one_message_are_told_apart(self):
        run_context = _Thread()
        period = {"answer": "dated 2024", "reread": _read(INVOICES, **PERIOD_2024)}
        totals, lines = "Invoices 2025; columns: total", "Invoices from Beta 2025, all lines; columns: item"

        await _tool_call(_read(INVOICES, **PERIOD_2025), run_context, "c1", request=totals, **period)
        await _tool_call(_read(INVOICES, **PERIOD_2025), run_context, "c2", request=lines, **period)

        noted = await RequestChanges.noted(run_context)
        assert f'Instead of "{totals}"' in noted["c1"].text
        assert f'Instead of "{lines}"' in noted["c2"].text
        asked = Message.from_string(role="user", content="Totals of 2025, then the lines from Beta")
        [joined] = RequestChanges.into([asked], [noted["c1"].text, noted["c2"].text])
        assert joined.content.count("Everything else I asked for stays as it is.") == 2

    @pytest.mark.parametrize(
        ("answer", "reread"),
        [
            ("yes", None),
            (AS_UNDERSTOOD, None),
            ("no", None),
        ],
        ids=["yes", "as-understood", "no"],
    )
    @pytest.mark.asyncio
    async def test_an_answer_that_changes_no_request_is_not_noted(
        self, answer: str, reread: ExtractionRequestAnswer | None
    ):
        run_context = _Thread()

        await _tool_call(_read(INVOICES, **PERIOD_2025), run_context, answer=answer, reread=reread)

        assert await RequestChanges.noted(run_context) == {}

    @pytest.mark.parametrize(
        ("reread", "reason"),
        [
            (_read(INVOICES_2025, fields=""), "With this answer the request names no columns"),
            (
                _read(INVOICES_2025).model_copy(update={"is_table_request": False}),
                "could not be read as a change to the table request",
            ),
        ],
        ids=["no-columns", "no-table-request"],
    )
    @pytest.mark.asyncio
    async def test_a_reply_that_goes_back_to_the_model_changes_no_table_but_its_words_are_the_users(
        self, reread: ExtractionRequestAnswer, reason: str
    ):
        """The model reads the reply and calls again, so the result quotes it, and a folder named there does not count
        as the model's."""
        run_context, answer = _Thread(), "just tell me what is in invoices/2025"
        folder = {"path_glob": "invoices/2025/**"}

        result = await _tool_call(_read(INVOICES), run_context, answer=answer, reread=reread, said=("invoice totals",))
        listed = await _document_tool("list_knowledge_documents", {**folder, **PERIOD_2025}, run_context)
        extracted = await _tool_call(
            _read(INVOICES_2025, **PERIOD_2025), run_context, "c2", asks=False, said=("invoice totals",)
        )

        assert isinstance(result, ToolResultEvent)
        assert await RequestChanges.noted(run_context) == {"c1": RequestChange(text=None, user_words=answer)}
        assert "invoices/undated.pdf" not in listed
        assert extracted.selection.any_of == [KnowledgeDocumentCriteria(**folder)]
        assert f'"{answer}"' in result.content
        assert reason in result.content
        assert "call extract_records again with the whole request" in result.content
        assert CHANGED_IN_FORM not in result.content
        assert CHANGED_IN_FORM not in await _table_result(run_context)

    @pytest.mark.asyncio
    async def test_a_dialog_that_leaves_no_columns_shows_the_model_the_corrected_parts(self):
        answer = _dialog(where=0, documents="dated 2024", rows=0, columns="only the number of invoices")

        result = await _tool_call(
            _read(INVOICES, **PERIOD_2025), _Thread(), answer=answer, reread=_read(INVOICES, fields="", **PERIOD_2024)
        )

        assert isinstance(result, ToolResultEvent)
        assert "dated 2024" in result.content
        assert "only the number of invoices" in result.content
        assert "the values each row should hold" in result.content

    @pytest.mark.parametrize("typed", ["", "dated 2024"])
    @pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
    def test_the_changed_table_is_worded_in_the_users_language(self, locale: str, typed: str):
        """The model answers in the language of the user's last message, which this becomes part of."""
        changed = UnderstoodRequest.changed(_read(INVOICES), "Invoices 2025", typed, AgentLocaleHandler(locale))

        opening = {
            "en": "(I changed one table",
            "de": "(Ich habe eine Tabelle",
            "fr": "(J'ai modifié un tableau",
            "it": "(Ho modificato una tabella",
        }
        assert changed.startswith(opening[locale])
        assert (f'"{typed}"' in changed) is bool(typed)
        assert '""' not in changed
        assert '"Invoices 2025"' in changed
        assert "invoices/**" in changed
        assert "%{" not in changed

    @pytest.mark.asyncio
    async def test_after_a_change_the_same_answer_may_extract_again_and_knows_the_changed_words(self):
        """A second table asked for in the same message must not be refused; a folder the user wrote into the form
        counts as written by the user."""
        folder = RequestedLocation(collection=None, path_glob="invoices/2024/**", path_regex=None)
        run_context = _Thread()
        await _tool_call(
            _read(INVOICES, **PERIOD_2025),
            run_context,
            answer=_dialog(where="invoices/2024"),
            reread=_read(folder, **PERIOD_2024),
        )

        second = await _tool_call(_read(folder, **PERIOD_2024), run_context, "c2")

        assert isinstance(second, ExtractRecordsEvent)
        assert second.selection.any_of == [KnowledgeDocumentCriteria(path_glob="invoices/2024/**")]

    @pytest.mark.parametrize(
        ("answer", "stays"),
        [
            ("Values to extract: number", False),
            (_dialog(where=0, documents=0, rows=0, columns="number"), False),
            (_dialog(where=0, documents=0, rows=1, columns=0), False),
            ("Location: invoices/2025", True),
            (_dialog(where="invoices/2025", documents=0, rows=0, columns=0), True),
        ],
        ids=["typed-columns", "dialog-columns", "dropped-rows", "typed-location", "dialog-location"],
    )
    @pytest.mark.asyncio
    async def test_later_calls_keep_the_models_year_folder_only_when_the_user_wrote_it_into_the_form(
        self, answer: str, stays: bool
    ):
        """The changed request is shown with its Location, which was the model's unless the user wrote one."""
        run_context = _Thread()
        folder = {"path_glob": "invoices/2025/**"}
        first = await _tool_call(
            _read(INVOICES_2025, instructions="hardware"),
            run_context,
            answer=answer,
            reread=_read(INVOICES_2025, fields="number"),
            said=("invoice totals",),
        )

        listed = await _document_tool("list_knowledge_documents", {**folder, **PERIOD_2025}, run_context)
        selected = await _document_tool(
            "select_knowledge_documents", {"any_of": [folder], "fields": "number", **PERIOD_2025}, run_context
        )
        extracted = await _tool_call(
            _read(INVOICES_2025, **PERIOD_2025), run_context, "c2", asks=False, said=("invoice totals",)
        )

        assert first.selection.any_of == [KnowledgeDocumentCriteria(**folder)]
        assert ("invoices/undated.pdf" in listed) is not stays
        assert ("invoices/undated.pdf" in selected) is not stays
        assert extracted.selection.any_of == [
            KnowledgeDocumentCriteria(path_glob="invoices/2025/**" if stays else "invoices/**")
        ]

    @pytest.mark.asyncio
    async def test_a_changed_call_whose_steps_run_again_notes_the_same_change(self):
        run_context = _Thread()
        change = {"answer": "Document Condition: dated 2024", "reread": _read(INVOICES, **PERIOD_2024)}
        first = await _tool_call(_read(INVOICES, **PERIOD_2025), run_context, "c1", **change)
        noted = await RequestChanges.noted(run_context)

        replayed = await _tool_call(_read(INVOICES, **PERIOD_2025), run_context, "c1", **change)

        assert replayed.selection == first.selection
        assert await RequestChanges.noted(run_context) == noted

    @pytest.mark.parametrize(("answer", "changed"), [(_dialog(where="archive"), True), (AS_UNDERSTOOD, False)])
    @pytest.mark.asyncio
    async def test_a_place_that_holds_nothing_is_the_users_change_only_when_they_wrote_it(
        self, answer: str, changed: bool
    ):
        nowhere = _read(RequestedLocation(collection=None, path_glob="archive/**", path_regex=None))
        run_context = _Thread()

        result = await _tool_call(nowhere, run_context, answer=answer, reread=nowhere)

        assert isinstance(result, ToolResultEvent)
        assert "so nothing was extracted" in result.content
        assert (f"{CHANGED_IN_FORM} {NO_TABLE_FOR_THE_CHANGE}" in result.content) is changed
        assert ("c1" in await RequestChanges.noted(run_context)) is changed

    @pytest.mark.asyncio
    async def test_a_correction_without_columns_asks_for_a_new_call_and_lets_it_run(self):
        run_context = _Thread()

        result = await _tool_call(
            _read(INVOICES), run_context, answer="Values to extract: none", reread=_read(INVOICES, fields="")
        )
        next_one = await _tool_call(_read(INVOICES), run_context, "c2")

        assert isinstance(result, ToolResultEvent)
        assert "names no columns" in result.content
        assert "could not be read as a change" not in result.content
        assert CHANGED_IN_FORM not in result.content
        assert isinstance(next_one, ExtractRecordsEvent)

    @pytest.mark.asyncio
    async def test_the_profiles_columns_survive_values_the_user_writes(self):
        request = await _tool_call(
            _read(INVOICES, fields="number"),
            _Thread(),
            answer=_dialog(columns="gross total"),
            reread=_read(INVOICES, fields="gross total"),
            columns="invoice number, date",
        )

        assert request.fields == "invoice number, date, gross total"

    @pytest.mark.parametrize("no_table", [None, _read().model_copy(update={"is_table_request": False})])
    @pytest.mark.asyncio
    async def test_a_reply_that_is_no_table_request_goes_back_to_the_model_and_a_new_call_is_asked_again(
        self, no_table: ExtractionRequestAnswer | None
    ):
        run_context = _Thread()

        result = await _tool_call(_read(INVOICES), run_context, answer="who wrote these invoices?", reread=no_table)
        next_one = await _tool_call(_read(INVOICES), run_context, "c2", answer=None)

        assert isinstance(result, ToolResultEvent)
        assert (result.tool_call_id, result.name) == ("c1", "extract_records")
        assert '"who wrote these invoices?"' in result.content
        assert CHANGED_IN_FORM not in result.content
        assert "nothing was extracted" in result.content
        assert isinstance(next_one, ExtractionCallFormRequestEvent)

    @pytest.mark.asyncio
    async def test_a_type_outside_the_profile_is_refused_after_a_correction_too(self):
        contracts = _scope().model_copy(update={"restricting_types": [DocumentType.CONTRACT]})
        listing = KnowledgeDocumentListing.from_summaries(
            [_summary("msa.pdf").model_copy(update={"document_type": "contract", "document_types": ["contract"]})]
        )

        run_context = _Thread()

        result = await _tool_call(
            _read(),
            run_context,
            answer="Document Condition: only invoices",
            reread=_read(document_types=[DocumentType.INVOICE]),
            scope=contracts,
            listing=listing,
        )

        assert isinstance(result, ToolResultEvent)

        assert "does not read invoice" in result.content
        assert result.content.endswith(f"{CHANGED_IN_FORM} {NO_TABLE_FOR_THE_CHANGE}")
        assert "c1" in await RequestChanges.noted(run_context)

    @pytest.mark.asyncio
    async def test_the_second_options_read_every_document_and_keep_every_row(self):
        answer = _dialog(where=1, rows=1)

        request = await _tool_call(_read(INVOICES, fields="number", instructions="hardware"), _Thread(), answer=answer)

        assert request.selection.any_of == [KnowledgeDocumentCriteria()]
        assert request.instructions is None

    @pytest.mark.asyncio
    async def test_a_typed_no_declines_and_the_model_is_told(self):
        result = await _tool_call(_read(INVOICES, fields="number"), _Thread(), answer="No")

        assert isinstance(result, ToolResultEvent)
        assert result.tool_call_id == "c1"
        assert "declined this extraction" in result.content

    @pytest.mark.asyncio
    async def test_a_written_collection_limits_the_extraction_to_it(self):
        contracts = RequestedLocation(collection="legal-db/contracts", path_glob=None, path_regex=None)

        request = await _tool_call(
            _read(INVOICES, fields="number"),
            _Thread(),
            answer=_dialog(where="legal-db/contracts"),
            reread=_read(contracts, fields="number"),
            listing=_two_collections(),
        )

        assert isinstance(request, ExtractRecordsEvent)
        assert request.selection.any_of == [KnowledgeDocumentCriteria(collection="legal-db/contracts")]

    @pytest.mark.asyncio
    async def test_with_several_collections_the_form_names_them_and_shows_a_chosen_one(self):
        contracts = RequestedLocation(collection="legal-db/contracts", path_glob=None, path_regex=None)
        form = await _tool_call(_read(contracts, fields="number"), _Thread(), answer=None, listing=_two_collections())

        where = form.questions[0]
        assert where.options[0].description == "legal-db/contracts"
        assert "Collections: finance-db/invoices (2), legal-db/contracts (1)" in where.question

    def test_the_form_replaces_the_yes_no_approval(self):
        assert RecordExtraction.tool_options.default_approval == ToolApprovalPolicy.NEVER

    def test_the_tool_takes_the_request_in_words_and_nothing_that_could_disagree_with_it(self):
        """Criteria next to the words could contradict them; the words go through the agent's reading step (#573)."""
        properties = ExtractRecordsRequest.model_json_schema()["properties"]

        assert set(properties) == {"request", "confirm_sample"}

    @pytest.mark.asyncio
    async def test_one_answer_confirms_once_and_a_redelivered_call_still_runs(self):
        run_context = _Thread()

        first = await _tool_call({"confirm_sample": True}, run_context, "c1")
        redelivered = await _tool_call({"confirm_sample": True}, run_context, "c1")
        second = await _tool_call({"confirm_sample": True}, run_context, "c2")

        assert isinstance(first, ExtractRecordsEvent)
        assert isinstance(redelivered, ExtractRecordsEvent)
        assert isinstance(second, ToolResultEvent)
        assert "the rest waits for the user" in second.content

    @pytest.mark.asyncio
    async def test_a_sample_uses_up_the_answer_so_confirming_waits_for_the_user(self):
        run_context = _Thread()
        sample = RecordsExtractedEvent(
            extraction_id="x", summary="s", table="| a |", row_count=1, tool_call_id="c1", awaiting_confirmation=True
        )
        result = await RecordExtraction.extract_tool_result_step(
            MagicMock(), extracted=sample, decided=_decided("c1"), run_context=run_context, **_kept_in()
        )

        refused = await _tool_call({"confirm_sample": True}, run_context, "c2")

        assert "only a sample of the selection" in result.content
        assert "confirm_sample set to true" in result.content
        assert isinstance(refused, ToolResultEvent)
        assert "the rest waits for the user" in refused.content

    @pytest.mark.asyncio
    async def test_a_sample_does_not_stop_a_new_extraction_in_the_same_answer(self):
        run_context = _Thread()
        sample = RecordsExtractedEvent(extraction_id="x", summary="s", tool_call_id="c1", awaiting_confirmation=True)
        await RecordExtraction.extract_tool_result_step(
            MagicMock(), extracted=sample, decided=_decided("c1"), run_context=run_context, **_kept_in()
        )

        request = await _tool_call(_read(INVOICES, fields="item"), run_context, "c2")

        assert isinstance(request, ExtractRecordsEvent)

    @pytest.mark.asyncio
    async def test_a_complete_extraction_leaves_confirming_open(self):
        run_context = _Thread()
        whole = RecordsExtractedEvent(extraction_id="x", summary="s", table="| a |", row_count=1, tool_call_id="c1")

        result = await RecordExtraction.extract_tool_result_step(
            MagicMock(), extracted=whole, decided=_decided("c1"), run_context=run_context, **_kept_in()
        )

        assert run_context.values == {}
        assert "only a sample" not in result.content

    @pytest.mark.asyncio
    async def test_the_model_reads_the_summary_and_is_told_not_to_retype_the_table(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)

        assert await answers_an_extraction_call(table, _decided("c1"))
        result = await RecordExtraction.extract_tool_result_step(
            TableAgent(), extracted=table, decided=_decided("c1"), run_context=_Thread(), **_kept_in()
        )

        assert result.tool_call_id == "c1"
        assert "Do not write a table" in result.content
        assert f"the first 1 of its 1 rows, and can download all of them as {UNDATED_TABLE}" in result.content
        assert "| a.pdf | a.pdf | x | 1 |" in result.content

    @pytest.mark.asyncio
    async def test_a_table_extracted_in_place_of_a_lost_one_is_said_to_be_new(self):
        run_context = _Thread()
        lost = ExtractedTableFile(bucket="b", key="k", filename="invoices.csv", size=1, row_count=402)
        await LostTables.add(run_context, ExtractedTableEntry(extraction_id="old", file=lost, locale="en"))
        again = RecordsExtractedEvent(extraction_id="x", summary="s", table="| a |", row_count=1, tool_call_id="c1")

        result = await RecordExtraction.extract_tool_result_step(
            MagicMock(), extracted=again, decided=_decided("c1"), run_context=run_context, **_kept_in()
        )

        assert "the earlier table invoices.csv (402 rows) is gone" in result.content
        assert "how many rows each of the two has when the numbers differ" in result.content

    @pytest.mark.asyncio
    async def test_a_table_is_kept_for_aggregation_only_where_the_blueprint_offers_it(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        offering, plain = _Thread(), _Thread()

        offered = await RecordExtraction.extract_tool_result_step(
            AggregatingAgent(), extracted=table, decided=_decided("c1"), run_context=_Thread(), **_kept_in(offering)
        )
        not_offered = await RecordExtraction.extract_tool_result_step(
            TableAgent(), extracted=table, decided=_decided("c1"), run_context=_Thread(), **_kept_in(plain)
        )

        kept = await ExtractedTables.load(offering, "tables")
        assert [(entry.extraction_id, entry.file, entry.sample) for entry in kept] == [("x1", table.file, False)]
        assert "call aggregate_extracted_table with table x1" in offered.content
        assert "read every row with read_extracted_table_rows with table x1" in offered.content
        assert await ExtractedTables.load(plain, "tables") == []
        assert "read_extracted_table_rows" not in not_offered.content
        assert "aggregate_extracted_table" not in not_offered.content
        assert "When the summary gives no figure for what was asked" in not_offered.content

    @pytest.mark.asyncio
    async def test_a_sample_above_the_ceiling_is_kept_as_a_sample_though_no_one_can_confirm_it(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1", sample=True, above_ceiling=True)
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        thread = _Thread()

        await RecordExtraction.extract_tool_result_step(
            AggregatingAgent(), extracted=table, decided=_decided("c1"), run_context=_Thread(), **_kept_in(thread)
        )

        assert (table.sample, table.awaiting_confirmation) == (True, False)
        assert [entry.sample for entry in await ExtractedTables.load(thread, "tables")] == [True]

    @pytest.mark.asyncio
    async def test_a_table_is_not_kept_when_the_profile_disables_both_table_tools(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        thread = _Thread()

        result = await RecordExtraction.extract_tool_result_step(
            AggregatingAgent(),
            extracted=table,
            decided=_decided("c1"),
            run_context=_Thread(),
            **_kept_in(thread, disabled=["aggregate_extracted_table", "read_extracted_table_rows"]),
        )

        assert await ExtractedTables.load(thread, "tables") == []
        assert "aggregate_extracted_table" not in result.content
        assert "read_extracted_table_rows" not in result.content
        assert "When the summary gives no figure for what was asked" in result.content

    @pytest.mark.asyncio
    async def test_a_table_is_kept_for_reading_when_only_the_aggregation_is_disabled(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        thread = _Thread()

        result = await RecordExtraction.extract_tool_result_step(
            AggregatingAgent(),
            extracted=table,
            decided=_decided("c1"),
            run_context=_Thread(),
            **_kept_in(thread, disabled=["aggregate_extracted_table"]),
        )

        assert [entry.extraction_id for entry in await ExtractedTables.load(thread, "tables")] == ["x1"]
        assert "aggregate_extracted_table" not in result.content
        assert "read every row with read_extracted_table_rows with table x1" in result.content

    @pytest.mark.asyncio
    async def test_a_table_is_kept_for_the_sandbox_while_code_interpreter_is_on(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        thread, run_context = _Thread(), _Thread()
        await run_context.set(RequestedFeatures.RUN_CONTEXT_KEY, [ChatFeature.CODE_INTERPRETER.value])

        result = await RecordExtraction.extract_tool_result_step(
            SandboxTableAgent(),
            extracted=table,
            decided=_decided("c1"),
            run_context=run_context,
            **_kept_in(thread, disabled=["aggregate_extracted_table", "read_extracted_table_rows"]),
        )

        assert [entry.extraction_id for entry in await ExtractedTables.load(thread, "tables")] == ["x1"]
        filename = SandboxWorkspace.table_filename(table.extraction_id, table.file.filename)
        assert f"also the file {filename} in this conversation's folder of the code" in result.content
        assert "read_extracted_table_rows" not in result.content

    @pytest.mark.asyncio
    async def test_the_sandbox_is_not_named_while_code_interpreter_is_off(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)

        result = await RecordExtraction.extract_tool_result_step(
            SandboxTableAgent(), extracted=table, decided=_decided("c1"), run_context=_Thread(), **_kept_in()
        )

        assert "code sandbox" not in result.content
        assert "read_extracted_table_rows" in result.content

    @pytest.mark.asyncio
    async def test_a_kept_table_remembers_the_locale_it_was_written_in(self, store: _Store):
        run = _run(file_count=1, tool_call_id="c1")
        table = await ExtractionTable.assemble(run, [_result(run, "a.pdf", [{"item": "x", "amount": 1}], store)], T)
        thread = _Thread()

        await RecordExtraction.extract_tool_result_step(
            AggregatingAgent(),
            extracted=table,
            decided=_decided("c1"),
            run_context=_Thread(),
            **_kept_in(thread, t=AgentLocaleHandler("de")),
        )

        assert [entry.locale for entry in await ExtractedTables.load(thread, "tables")] == ["de"]

    @pytest.mark.asyncio
    async def test_an_answer_without_a_table_hands_back_only_the_summary(self):
        answer = RecordsExtractedEvent(extraction_id="x", summary="No document matches.", tool_call_id="c1")

        assert not await answers_an_extraction_call(answer, _decided("c2"))
        result = await RecordExtraction.extract_tool_result_step(
            MagicMock(), extracted=answer, decided=_decided("c1"), run_context=_Thread(), **_kept_in()
        )

        assert result.content == "No document matches."

    @pytest.mark.parametrize(
        "table_tools",
        [
            [AGGREGATE_EXTRACTED_TABLE_TOOL],
            [RUN_COMMAND_TOOL],
            [AGGREGATE_EXTRACTED_TABLE_TOOL, READ_EXTRACTED_TABLE_ROWS_TOOL, RUN_COMMAND_TOOL],
        ],
    )
    def test_a_model_that_can_compute_a_total_is_given_no_sum_over_all_rows(self, table_tools: list[str]):
        content = RecordsToolResult.content(_extracted_with_sums(), table_tools)

        assert "202900" not in content
        assert "no total has been computed" in content

    @pytest.mark.parametrize("table_tools", [[], [READ_EXTRACTED_TABLE_ROWS_TOOL]])
    def test_a_model_without_a_way_to_compute_keeps_the_sums_for_questions_about_every_row(
        self, table_tools: list[str]
    ):
        content = RecordsToolResult.content(_extracted_with_sums(), table_tools)

        assert content.startswith("s\n\n**Sums over all 2 rows:** Fee 202900\nThese sums count every row of the table")

    def test_a_sandbox_without_the_tables_file_to_open_computes_nothing(self):
        extracted = _extracted_with_sums().model_copy(update={"file": None})

        content = RecordsToolResult.content(extracted, [RUN_COMMAND_TOOL])

        assert "Fee 202900" in content
        assert "compute it in code" not in content

    @pytest.mark.parametrize(
        ("table_tools", "told", "not_told"),
        [
            ([RUN_COMMAND_TOOL], "compute it in code with run_command", "point to the file"),
            ([], "point to the file", "run_command"),
            ([AGGREGATE_EXTRACTED_TABLE_TOOL, RUN_COMMAND_TOOL], "call aggregate_extracted_table", "point to the file"),
        ],
    )
    def test_a_figure_the_summary_lacks_goes_to_the_first_tool_that_can_compute_it(
        self, table_tools: list[str], told: str, not_told: str
    ):
        content = RecordsToolResult.content(_extracted_with_sums(), table_tools)

        assert told in content
        assert not_told not in content

    def test_a_long_table_reaches_the_model_only_in_part(self):
        rows = "\n".join(f"| row {index} | {'x' * 80} |" for index in range(500))
        extracted = RecordsExtractedEvent(extraction_id="x", summary="s", table=rows, row_count=500, tool_call_id="c")

        assert len(RecordsToolResult.content(extracted)) < 2_500


@pytest.mark.parametrize("table", ["| a |", ""], ids=["table", "no table"])
def test_a_model_is_told_to_pass_on_that_matches_may_be_missing(table: str):
    extracted = _extracted_with_sums().model_copy(update={"table": table})

    warned = RecordsToolResult.content(extracted.model_copy(update={"matches_may_be_missing": True}))

    assert warned.endswith(MATCHES_MAY_BE_MISSING)
    assert "may be missing" not in RecordsToolResult.content(extracted)


@pytest.mark.asyncio
@pytest.mark.parametrize("by_name", [0, 3])
async def test_the_table_says_whether_a_name_left_documents_out(store: _Store, by_name: int):
    run = _run(file_count=1, metadata=DocumentMetadataCounts(matched=1, excluded=4, excluded_by_name=by_name))

    table = await ExtractionTable.assemble(run, [_result(run, "a.pdf")], T)

    assert table.matches_may_be_missing is bool(by_name)
    assert ("**Matches may be missing:** 3 documents" in table.summary) is bool(by_name)


def test_an_answer_without_a_table_says_whether_a_name_left_documents_out():
    request = ExtractRecordsEvent(collections=[FINANCE], fields="amount")
    counts = DocumentMetadataCounts(excluded=3, excluded_by_name=3)

    assert ExtractionPlanner.answer(request, "s", counts).matches_may_be_missing
    assert not ExtractionPlanner.answer(request, "s").matches_may_be_missing


@pytest.mark.parametrize("table_tools", [["aggregate_extracted_table"], ["run_command"]])
def test_a_model_that_can_compute_is_told_of_several_currencies(table_tools: list[str]):
    extracted = _extracted_with_sums().model_copy(update={"unit_columns": ["Currency"]})

    content = RecordsToolResult.content(extracted, table_tools)

    assert "several currencies or units (Currency), so there is no overall total, change or percentage" in content
    assert "202900" not in content


@pytest.mark.parametrize("table_tools", [["aggregate_extracted_table"], ["run_command"], []])
def test_a_model_is_told_which_of_the_two_amounts_to_compare(table_tools: list[str]):
    columns = ["Path", "File", "Amount before discount", "Discount percent", "Amount after discount"]
    head = f"| {' | '.join(columns)} |\n| {' | '.join(['---'] * 5)} |\n| a.pdf | a.pdf | 653.87 | 12 | 575.41 |"
    extracted = _extracted_with_sums().model_copy(update={"columns": columns, "table": head})

    content = RecordsToolResult.content(extracted, table_tools)

    assert "twice, as Amount before discount and as Amount after discount" in content
    assert "report only the differences to that one" in content
    assert content.index("twice, as Amount") < content.index("Its first rows:")


def test_a_model_is_told_of_no_second_amount_where_there_is_one():
    content = RecordsToolResult.content(_extracted_with_sums(), ["run_command"])

    assert "Each amount stands in this table twice" not in content


def test_a_model_is_not_told_of_several_currencies_where_the_rows_hold_one():
    content = RecordsToolResult.content(_extracted_with_sums(), ["aggregate_extracted_table"])

    assert "several currencies" not in content


def _extracted_with_sums() -> RecordsExtractedEvent:
    return RecordsExtractedEvent(
        extraction_id="x",
        summary="s",
        sums="**Sums over all 2 rows:** Fee 202900",
        table="| a |",
        file=ExtractedTableFile(bucket="b", key="k", filename="t.csv", size=1, row_count=2),
        tool_call_id="c",
    )


class TableAgent(Agent):
    tools = ToolLoop.over(KnowledgeDocumentTools, RecordSelectionTools, RecordExtraction)

    @step()
    async def open_step(self, event: UserMessageEvent) -> Conversation.ContextualizeRequest:
        return Conversation.contextualize(history=event.messages, message=event)

    @step()
    async def loop_step(self, ctx: Conversation.Contextualized) -> ToolLoop.RunRequest:
        return TableAgent.tools.run(ctx.history)

    @step()
    async def extract_step(self, finished: ToolLoop.Finished) -> RecordExtraction.ExtractRequest:
        return RecordExtraction.extract(_selection(), "item", [FINANCE])

    @step()
    async def answer_step(self, extracted: RecordExtraction.Extracted) -> Conversation.CompleteRequest:
        return Conversation.complete(answer=LLMEvent(), stop=StopEvent())


class AggregatingAgent(TableAgent):
    tools = ToolLoop.over(KnowledgeDocumentTools, RecordSelectionTools, RecordExtraction, ExtractedTableTools)


class SandboxTableAgent(TableAgent):
    tools = ToolLoop.over(
        KnowledgeDocumentTools, RecordSelectionTools, RecordExtraction, ExtractedTableTools, SandboxTools
    )


class TableAgentConfig(RecordExtractionFields, ToolLoopFields, AgentConfig):
    pass


def test_a_blueprint_calling_and_offering_the_extraction_validates():
    TableAgent.validate_workflow(TableAgentConfig)

    installed = {capability.__name__ for capability in TableAgent.installed_capabilities()}
    assert {"RecordExtraction", "ToolLoop", "Conversation"} <= installed
    assert {"plan_extraction_step", "extract_document_step", "assemble_table_step", "extract_tool_call_step"} <= {
        step.__name__ for step in TableAgent.get_steps()
    }


def test_a_config_without_the_extraction_settings_is_refused():
    class LoopOnlyConfig(ToolLoopFields, AgentConfig):
        pass

    with pytest.raises(ValueError, match="RecordExtractionFields"):
        TableAgent.validate_workflow(LoopOnlyConfig)


SELECTION_TOOLS = "swiss_ai_hub.agent.capabilities.record_extraction.record_selection_tools"


def _selection_tools(user_text: str = "", discovery: bool = False) -> RecordSelectionTools:
    config = _config()
    config.knowledge_documents.discovery = discovery
    context = ToolContext(agent_config=config, displayer=MagicMock(spec=EventDisplayer), t=T, user_text=user_text)
    return RecordSelectionTools(context)


def _two_collection_scope() -> KnowledgeDocumentRunScope:
    return KnowledgeDocumentRunScope(
        collections=[
            KnowledgeDocumentCollection(identifier="finance/invoices", collection=FINANCE, label="Finance"),
            KnowledgeDocumentCollection(identifier="legal/contracts", collection=LEGAL, label="Legal"),
        ]
    )


@pytest.mark.asyncio
async def test_selecting_a_collection_outside_the_scope_fails_the_call_naming_the_collections_in_scope():
    resolve = AsyncMock(side_effect=AssertionError("nothing is resolved for a collection outside the scope"))
    with (
        patch(f"{SELECTION_TOOLS}.KnowledgeDocumentScope.for_tool", AsyncMock(return_value=_two_collection_scope())),
        patch(f"{SELECTION_TOOLS}.KnowledgeDocumentSelector.resolve", resolve),
    ):
        tools = _selection_tools()
        any_of = [KnowledgeDocumentCriteria(path_glob="2025/**"), KnowledgeDocumentCriteria(collection="legal")]
        with pytest.raises(LookupError) as refused:
            await tools.select_knowledge_documents(any_of=any_of, fields="amount")

    message = str(refused.value)
    assert message.startswith("No collection 'legal' in scope.")
    assert "finance/invoices (Finance), legal/contracts (Legal)" in message


INVOICE_PATHS = ("invoices/2024/a.pdf", "invoices/2024/b.pdf", "invoices/2025/c.pdf", "invoices/undated.pdf")


async def _selected(
    any_of: list[KnowledgeDocumentCriteria],
    *paths: str,
    user_text: str = "",
    discovery: bool = False,
    **arguments: Any,
) -> str:
    """The selection tool's report over a real selection of these documents."""
    listing = KnowledgeDocumentListing.from_summaries([_summary(path) for path in paths or INVOICE_PATHS])
    with (
        patch(f"{SELECTION_TOOLS}.KnowledgeDocumentScope.for_tool", AsyncMock(return_value=_scope())),
        patch(f"{SELECTOR}.KnowledgeDocumentReader.list_documents", AsyncMock(return_value=listing)),
    ):
        return await _selection_tools(user_text, discovery).select_knowledge_documents(
            any_of=any_of, fields="amount", **arguments
        )


class TestSelectingWithAPeriod:
    @pytest.mark.asyncio
    async def test_the_count_is_after_the_period_and_the_left_out_paths_are_named(self):
        report = await _selected([KnowledgeDocumentCriteria(path_glob="invoices/**")], **PERIOD_2025)

        assert report.startswith("Selected documents: 2, extracted in one answer")
        assert (
            "The period left out 2 documents dated outside it by their path: 'invoices/2024/a.pdf', "
            "'invoices/2024/b.pdf'. 1 of the selected documents have no date in their path and are kept."
        ) in report
        assert "- invoices/undated.pdf" in report
        assert "- invoices/2024/a.pdf" not in report

    @pytest.mark.asyncio
    async def test_more_left_out_paths_than_named_are_counted(self):
        paths = [f"invoices/2024/{index:02}.pdf" for index in range(PathDateCounts.EXCLUDED_EXAMPLE_LIMIT + 3)]

        report = await _selected([KnowledgeDocumentCriteria()], *paths, "invoices/2025/c.pdf", **PERIOD_2025)

        assert "The period left out 13 documents" in report
        assert "'invoices/2024/09.pdf' and 3 more." in report

    @pytest.mark.asyncio
    async def test_a_period_that_leaves_nothing_says_so_with_the_paths_and_their_years(self):
        report = await _selected([KnowledgeDocumentCriteria(path_glob="invoices/2024/**")], **PERIOD_2025)

        assert report.startswith("No document meets these conditions within the period, so nothing would be extracted.")
        assert "'invoices/2024/a.pdf', 'invoices/2024/b.pdf'" in report
        assert "The paths left out are dated in: 2024." in report

    @pytest.mark.asyncio
    async def test_an_unreadable_period_fails_the_call(self):
        everything = [KnowledgeDocumentCriteria()]

        with pytest.raises(ValueError, match="names no date"):
            await _selected(everything, period_start="last year")

    @pytest.mark.parametrize("regex", [None, ""])
    @pytest.mark.asyncio
    async def test_a_year_folder_that_repeats_the_period_is_widened(self, regex: str | None):
        criteria = KnowledgeDocumentCriteria(path_glob="invoices/2025/**", path_regex=regex)

        report = await _selected([criteria], user_text="invoice totals 2025", **PERIOD_2025)

        assert report.startswith("Selected documents: 2,")
        assert "- invoices/undated.pdf" in report

    @pytest.mark.parametrize(
        ("user_text", "discovery"),
        [("totals of invoices/2025", False), ("invoice totals 2025", True)],
        ids=["written-as-a-path", "discovery"],
    )
    @pytest.mark.asyncio
    async def test_a_year_folder_stays_when_the_user_wrote_it_or_discovery_extracts_it_as_passed(
        self, user_text: str, discovery: bool
    ):
        report = await _selected(
            [KnowledgeDocumentCriteria(path_glob="invoices/2025/**")],
            user_text=user_text,
            discovery=discovery,
            **PERIOD_2025,
        )

        assert report.startswith("Selected documents: 1,")
        assert "- invoices/undated.pdf" not in report

    @pytest.mark.asyncio
    async def test_without_a_period_the_report_is_as_before(self):
        report = await _selected([KnowledgeDocumentCriteria(path_glob="invoices/2025/**")])

        assert report == (
            "Selected documents: 1, extracted in one answer (about 1 minutes). Columns: amount. Examples:\n"
            "- invoices/2025/c.pdf\n"
            "If these are the documents the user asked about, you are done selecting: do not call "
            "select_knowledge_documents again with the same conditions, and do not narrow them only to make the "
            "selection smaller; the user decides that. Select again only with different conditions, when these "
            "documents are wrong."
        )
