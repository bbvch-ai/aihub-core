import asyncio
from typing import Annotated

from llama_index.core.tools.tool_spec.base import BaseToolSpec
from pydantic import TypeAdapter
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.generative_ai import ExtractionFileStore

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_fields import AgentToolFields
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import Row, TableAggregation
from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition, TableOperator
from swiss_ai_hub.agent.capabilities.record_extraction.table_measure import TableMeasure
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

AGGREGATE_EXTRACTED_TABLE_TOOL = "aggregate_extracted_table"
_MEASURES = TypeAdapter(list[TableMeasure])
_CONDITIONS = TypeAdapter(list[TableCondition])
# The columns the table adds itself, by their translation key; a field named like one is numbered apart from it.
_OWN_COLUMNS = ("collection", "path", "filename", "match")


class ExtractedTableTools(BaseToolSpec):
    """Lets the model count and add up the rows of a table `extract_records` made in this conversation, or that an
    agent it asked as a tool handed back, by condition and per group, without extracting again. The model sees only a
    table's first rows; every figure comes from code over the stored file, the same rows the user downloads."""

    spec_functions = [AGGREGATE_EXTRACTED_TABLE_TOOL]

    def __init__(self, context: ToolContext) -> None:
        self.context = context
        if not ExtractedTableTools.offered_for(context.agent_config):
            self.spec_functions = []

    @staticmethod
    def offered_for(config: AgentConfig) -> bool:
        """Wherever the profile can come by a table: its own document tools extract one, and an agent it may ask as a
        tool can hand one back."""
        extracts = isinstance(config, RecordExtractionFields) and config.knowledge_documents.enabled is True
        return extracts or isinstance(config, AgentToolFields) and config.agent_tools is not None

    @ToolOptions.of(
        label=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.aggregate.label"),
        approval_summary=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.aggregate.approval"),
    )
    async def aggregate_extracted_table(
        self,
        measures: Annotated[list[TableMeasure], "The figures to compute, e.g. a count and the sum of a quantity."],
        group_by: Annotated[
            list[str] | None, "Columns to give the figures per value of, e.g. a product, a unit or a currency."
        ] = None,
        where: Annotated[list[TableCondition] | None, "Conditions every counted row meets, all of them."] = None,
        table: Annotated[str | None, "The table's id or file name; the newest table when left out."] = None,
    ) -> str:
        """Counts, sums, minimums, maximums and averages over every row of a table extract_records made in this
        conversation, or that an agent asked as a tool handed back, optionally per group and only for rows meeting
        conditions. Use it for any count or total over
        part of a table (one product, a size, a period) or per group, instead of extracting again or adding up rows
        yourself. Add up amounts per unit or currency when the table has such a column. Conditions and groups ignore
        case, accents and repeated spaces."""
        entry = ExtractedTables.find(await ExtractedTables.load(self._thread(), self._agent_id()), table)
        stored = await ExtractionFileStore.read_table(entry.file)
        if stored is None:
            raise LookupError(
                "This table expired from storage; extract the rows again, or ask the agent that handed it back again, "
                "to compute over them."
            )
        columns, rows = stored
        conditions = _CONDITIONS.validate_python(where or [])
        figures = _MEASURES.validate_python(measures)
        named = [*(group_by or []), *(m.column for m in figures if m.column), *(c.column for c in conditions)]
        ExtractedTableTools._unambiguous(entry, columns, named)
        TableAggregation.resolved(columns, figures, group_by or [])
        counted = await asyncio.to_thread(TableAggregation.matching, columns, rows, conditions)
        report = await asyncio.to_thread(
            TableAggregation.report, columns, rows, figures, group_by or [], conditions, counted
        )
        notes = await asyncio.to_thread(ExtractedTableTools._notes, entry, columns, counted)
        return "\n".join([f"Table {entry.file.filename} (id {entry.extraction_id}): {report}", *notes])

    @staticmethod
    def _unambiguous(entry: ExtractedTableEntry, columns: list[str], names: list[str]) -> None:
        """A field named like a column the table adds itself is numbered apart ("File 2" beside "File"), so the field's
        own name ("file") could mean either column: only the name as the table shows it picks one."""
        t = AgentLocaleHandler(entry.locale)
        own = {TableAggregation.folded(t(f"agent.record_extraction.table.{key}")) for key in _OWN_COLUMNS}
        for name in names:
            wanted = TableAggregation.folded(name.replace("_", " "))
            if name in columns or wanted not in own:
                continue
            numbered = [
                column
                for column in columns
                if TableAggregation.folded(column).startswith(f"{wanted} ")
                and TableAggregation.folded(column)[len(wanted) + 1 :].isdigit()
            ]
            if numbered:
                shown = next(column for column in columns if TableAggregation.folded(column) == wanted)
                raise LookupError(
                    f"'{name}' could mean the column {shown} or {', '.join(numbered)}: name the column exactly as the "
                    "table shows it."
                )

    @staticmethod
    def _notes(entry: ExtractedTableEntry, columns: list[str], rows: list[Row]) -> list[str]:
        """What the figures cannot vouch for, which the answer must pass on. The Match and File columns are found in
        the language the table was written in, which a turn in another language would not find."""
        t = AgentLocaleHandler(entry.locale)
        notes = []
        if entry.sample:
            notes.append("This table holds only a sample of the selection; its figures are not the selection's.")
        unsure = ExtractedTableTools._rows_with(
            columns,
            rows,
            t("agent.record_extraction.table.match"),
            "equals",
            t("agent.record_extraction.table.match_unsure"),
        )
        if unsure:
            notes.append(f"{unsure} of the counted rows are marked unsure: they may not meet the user's condition.")
        partly = ExtractedTableTools._rows_with(
            columns,
            rows,
            t("agent.record_extraction.table.filename"),
            "contains",
            t("agent.record_extraction.table.partly_read"),
        )
        if partly:
            notes.append(f"{partly} of the counted rows come from documents read only in part: rows may be missing.")
        return notes

    @staticmethod
    def _rows_with(columns: list[str], rows: list[Row], column: str, operator: TableOperator, value: str) -> int:
        if column not in columns:
            return 0
        condition = TableCondition(column=column, operator=operator, value=value)
        return len(TableAggregation.matching(columns, rows, [condition]))

    def _thread(self) -> ThreadContext:
        run_context, topic = self.context.run_context, self.context.topic
        if run_context is None or topic is None:
            raise LookupError("Extracted tables belong to a conversation, and this run has none.")
        return ThreadContext.for_topic(run_context.redis, topic)

    def _agent_id(self) -> str:
        return self.context.agent_config.agent_id
