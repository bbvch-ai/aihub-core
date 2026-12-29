import asyncio
from typing import Annotated

from llama_index.core.tools.tool_spec.base import BaseToolSpec
from pydantic import TypeAdapter
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.generative_ai import ExtractionFileStore

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_fields import AgentToolFields
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.partly_read_documents import PartlyReadDocuments
from swiss_ai_hub.agent.capabilities.record_extraction.record_extraction_fields import RecordExtractionFields
from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import Row, TableAggregation
from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition
from swiss_ai_hub.agent.capabilities.record_extraction.table_date import TableDate
from swiss_ai_hub.agent.capabilities.record_extraction.table_measure import TableMeasure
from swiss_ai_hub.agent.capabilities.record_extraction.table_page import TablePage
from swiss_ai_hub.agent.capabilities.record_extraction.table_reading_budget import TableReadingBudget
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

AGGREGATE_EXTRACTED_TABLE_TOOL = "aggregate_extracted_table"
READ_EXTRACTED_TABLE_ROWS_TOOL = "read_extracted_table_rows"
_MEASURES = TypeAdapter(list[TableMeasure])
_CONDITIONS = TypeAdapter(list[TableCondition])
# The columns the table adds itself, by their translation key; a field named like one is numbered apart from it.
_OWN_COLUMNS = ("collection", "path", "filename", "match")
_BY_POSITION = " (first_row counts the rows meeting the conditions, not the row column)"
# The pages after this one that a page names, so the model reads them in one round instead of one per decision: a
# profile's ten decisions read a 1,200-row table only to row 1,167 one page at a time.
PAGES_AHEAD = 5
_NO_CONVERSATION = "Extracted tables belong to a conversation, and this run has none."
# A conversation can be shared: in a Teams channel every member asks in one thread. A table's rows go only to the
# user it was extracted for, as its download link does; the others keep the counts and first rows shown to everyone.
_NOT_YOURS = (
    "Table {name} was extracted for another person in this conversation, so its rows cannot be read for you. Ask "
    "for the table yourself (extract_records) to work on its rows."
)
_EXPIRED = (
    "This table expired from storage, so its rows cannot be read any more. Say so in your answer. To work on them, "
    "extract the rows again, or ask the agent that handed the table back again; when you do, say that too."
)


class ExtractedTableTools(BaseToolSpec):
    """Lets the model count and add up the rows of a table `extract_records` made in this conversation, or that an
    agent it asked as a tool handed back, by condition and per group, and read every row page by page, without
    extracting again. The model sees only a table's first rows with the result; every figure comes from code over the
    stored file, the same rows the user downloads, and every page says which rows it covers."""

    spec_functions = [AGGREGATE_EXTRACTED_TABLE_TOOL, READ_EXTRACTED_TABLE_ROWS_TOOL]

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

    @staticmethod
    def enabled_for(config: AgentConfig) -> list[str]:
        """The table tools the profile leaves on, so a result never points the model at one it cannot call."""
        if not isinstance(config, ToolLoopFields) or not ExtractedTableTools.offered_for(config):
            return []
        return [name for name in ExtractedTableTools.spec_functions if not config.tool_loop.is_disabled(name)]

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
        conditions. Use it for any total, over the whole table or part of it (one product, a size, a period), and for
        any count over part of it or per group, instead of extracting again or adding up rows yourself. Without
        conditions the figures cover every row, so leave out the rows the question does not mean with `where`. Add up
        amounts per unit or currency when the table has such a column; where the rows hold several, the result gives
        every figure per currency or unit, and the answer gives one total for each, never one added up. Grouped by
        several columns, the result also gives the figures per value of each single column and how many different
        values it has: take every total and every number of groups in the answer from those lines, never by adding up
        or counting groups yourself, and call it again for a figure no line gives. To count
        several conditions (topics, kinds, periods), call it once per condition, all calls side by side in one round,
        and give each count with the condition its result names. Conditions and groups ignore case, accents and
        repeated spaces."""
        entry, columns, rows = await self._stored(table)
        conditions = _CONDITIONS.validate_python(where or [])
        figures = _MEASURES.validate_python(measures)
        named = [*(group_by or []), *(m.column for m in figures if m.column), *(c.column for c in conditions)]
        ExtractedTableTools._unambiguous(entry, columns, named)
        TableAggregation.resolved(columns, figures, group_by or [])
        numbered, undated = await asyncio.to_thread(TableAggregation.filtered, columns, rows, conditions)
        counted = [row for _, row in numbered]
        # Before every other note: many groups must not cost the model the rows the figures leave out.
        left_out = TableDate.left_out(columns, undated)
        notes = await self._noted(entry, columns, rows, counted)
        whole = [] if conditions else ExtractedTableTools._over_every_row(len(rows), figures, bool(group_by))
        config = self.context.agent_config
        report = await asyncio.to_thread(
            TableAggregation.report,
            columns,
            rows,
            figures,
            group_by or [],
            conditions,
            counted,
            [*left_out, *notes, *whole],
            TableReadingBudget.page_tokens(config),
            TableReadingBudget.counter(config),
        )
        result = f"Table {entry.file.filename} (id {entry.extraction_id}): {report}"
        return await LostTables.noted(result, self.context.run_context)

    @ToolOptions.of(
        label=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.read_rows.label"),
        approval_summary=AgentLocaleString.from_i18n_path("agent.record_extraction.tools.read_rows.approval"),
    )
    async def read_extracted_table_rows(
        self,
        first_row: Annotated[
            int,
            "The position, from 1, of the first row to read among the rows meeting the conditions, not the number in "
            "the row column; each page says where the next one starts.",
        ] = 1,
        columns: Annotated[
            list[str] | None, "Only these columns, e.g. the supplier and the notice period; every column when left out."
        ] = None,
        where: Annotated[list[TableCondition] | None, "Conditions every row read meets, all of them."] = None,
        table: Annotated[str | None, "The table's id or file name; the newest table when left out."] = None,
    ) -> str:
        """Reads every row of a table extract_records made in this conversation, or that an agent asked as a tool
        handed back, page by page, for a question about what the rows say: a summary, a comparison, the rows that
        differ from the others, a grouping by meaning. Read only the columns the question needs, from row 1 on, until
        the last row or until the tool says this answer can read no more, and say how many rows the answer covers.
        When a page names the first_row of several following pages, read them side by side in one round. Matching
        the rows of two tables against each other (invoices against contracts) is code's work: use run_command on
        their CSV files when it is offered; otherwise read only the columns the match needs and say that an exact
        match of every row needs Code Interpreter.
        For counts and totals use aggregate_extracted_table. Never copy the rows into the answer: the user already
        has the table."""
        if first_row < 1:
            raise ValueError("first_row counts from 1.")
        entry, all_columns, rows = await self._stored(table)
        conditions = _CONDITIONS.validate_python(where or [])
        shown = columns or all_columns
        ExtractedTableTools._unambiguous(entry, all_columns, [*shown, *(c.column for c in conditions)])
        indices = [TableAggregation.column_index(all_columns, name) for name in shown]
        numbered, undated = await asyncio.to_thread(TableAggregation.filtered, all_columns, rows, conditions)
        left_out = TableDate.left_out(all_columns, undated)
        if not numbered:
            none = f"No row of table {entry.file.filename} (id {entry.extraction_id}) meets the conditions."
            return await LostTables.noted("\n".join([none, *left_out]), self.context.run_context)
        if first_row > len(numbered):
            past = f"Table {entry.file.filename} has {len(numbered)} rows to read; row {first_row} is past its end."
            return await LostTables.noted(past, self.context.run_context)
        projected = [(number, [row[index] for index in indices]) for number, row in numbered]
        header = [all_columns[index] for index in indices]
        config = self.context.agent_config
        counter = TableReadingBudget.counter(config)
        wanted = await asyncio.to_thread(
            TablePage.fitted, header, projected, first_row, TableReadingBudget.page_tokens(config), counter
        )
        page = await self._granted(header, projected, wanted)
        filtered = len(numbered) < len(rows)
        if page is None:
            return await LostTables.noted(ExtractedTableTools._out_of_room(wanted, filtered), self.context.run_context)
        notes = await self._noted(entry, all_columns, rows, [row for _, row in numbered])
        ahead = await self._ahead(header, projected, page)
        result = "\n".join(
            [
                ExtractedTableTools._covered(entry, page, projected, len(rows)),
                *ExtractedTableTools._next(page, len(numbered), filtered, ahead),
                *left_out,
                *notes,
                page.text.rstrip("\n"),
            ]
        )
        return await LostTables.noted(result, self.context.run_context)

    async def _granted(self, header: list[str], rows: list[tuple[int, Row]], wanted: TablePage) -> TablePage | None:
        """The page from `wanted.first` within what this answer may still read; None once it can read no more."""
        config = self.context.agent_config
        granted = await TableReadingBudget.grant(
            self._run_context(), wanted.tokens, TableReadingBudget.turn_tokens(config)
        )
        if granted >= wanted.tokens:
            return wanted
        shorter = await asyncio.to_thread(
            TablePage.fitted, header, rows, wanted.first, granted, TableReadingBudget.counter(config)
        )
        return None if shorter.cut or shorter.tokens > granted else shorter

    async def _ahead(self, header: list[str], rows: list[tuple[int, Row]], page: TablePage) -> list[int]:
        """The starts of the pages after `page` that this answer can still read whole. Each call takes its own share
        of the budget when it is read, so naming them grants nothing."""
        if page.last >= len(rows):
            return []
        config = self.context.agent_config
        room = await TableReadingBudget.left(self._run_context(), TableReadingBudget.turn_tokens(config))
        return await asyncio.to_thread(
            TablePage.starts,
            header,
            rows,
            page.last + 1,
            TableReadingBudget.page_tokens(config),
            room,
            PAGES_AHEAD,
            TableReadingBudget.counter(config),
        )

    @staticmethod
    def _covered(entry: ExtractedTableEntry, page: TablePage, readable: list[tuple[int, Row]], total: int) -> str:
        """Under conditions, positions among the matching rows and the row column's numbers in the table differ: both
        are named, so the model goes on by position."""
        table = f"Table {entry.file.filename} (id {entry.extraction_id})"
        if len(readable) == total:
            return f"{table}: rows {page.first} to {page.last} of {total}."
        numbers = f"rows {readable[page.first - 1][0]} to {readable[page.last - 1][0]} in the row column"
        return (
            f"{table}: matching rows {page.first} to {page.last} of {len(readable)} rows meeting the conditions, of "
            f"{total} in the table ({numbers})."
        )

    @staticmethod
    def _next(page: TablePage, readable: int, filtered: bool, ahead: list[int]) -> list[str]:
        cut = [f"Row {page.first} is longer than a page: its cells are cut where they end in …."] if page.cut else []
        if page.last >= readable:
            return [*cut, "These are the last rows: every row is read."]
        following = page.last + 1
        rows = ExtractedTableTools._rows(following, readable, filtered)
        by_position = _BY_POSITION if filtered else ""
        call = f"{rows} are not read yet: call again with first_row {following}{by_position}"
        others = [start for start in ahead if start != following]
        if not others:
            return [*cut, f"{call}."]
        listed = ", ".join(str(start) for start in others[:-1])
        also = f"{listed} and {others[-1]}" if listed else str(others[-1])
        return [
            *cut,
            f"{call}, and in the same round with first_row {also}: those pages fit this answer too, so read them side "
            "by side, one call each.",
        ]

    @staticmethod
    def _out_of_room(wanted: TablePage, filtered: bool) -> str:
        """Names only the rows of this page and no count of rows read: the budget may have gone to another table or
        to pages read side by side, and a page further on may have been read in the same round, so only the pages
        the model received tell what it covers."""
        rows = ExtractedTableTools._rows(wanted.first, wanted.last, filtered)
        by_position = _BY_POSITION if filtered else ""
        return (
            f"This answer cannot read more rows. {rows} are not read: answer only for the pages you received, say "
            f"which rows are not read, and offer to go on from first_row {wanted.first}{by_position} in the next "
            "message."
        )

    @staticmethod
    def _rows(first: int, last: int, filtered: bool) -> str:
        return f"Matching rows {first} to {last}" if filtered else f"Rows {first} to {last}"

    async def _stored(self, table: str | None) -> tuple[ExtractedTableEntry, list[str], list[Row]]:
        entry = ExtractedTables.find(await ExtractedTables.load(self._thread(), self._agent_id()), table)
        await self._check_owner(entry)
        stored = await ExtractionFileStore.read_table(entry.file)
        if stored is None:
            await LostTables.add(self.context.run_context, entry)
            raise LookupError(_EXPIRED)
        columns, rows = stored
        return entry, columns, rows

    async def _check_owner(self, entry: ExtractedTableEntry) -> None:
        """A run without a user has no one to hand rows to the wrong person; its tables are stored without an owner.
        No answer to whose it is means the file is gone, since its owner is stored with it."""
        user = self.context.user
        if user is None:
            return
        owned = await ExtractionFileStore.owned_by(entry.file, user)
        if owned is None:
            await LostTables.add(self.context.run_context, entry)
            raise LookupError(_EXPIRED)
        if not owned:
            raise PermissionError(_NOT_YOURS.format(name=entry.file.filename))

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
    def _over_every_row(rows: int, figures: list[TableMeasure], grouped: bool) -> list[str]:
        """Said next to the figure, where it is picked up: asked for the current contracts, a model summed the whole
        table, expired and replaced ones included, and gave that as their total."""
        if all(figure.function == "count" for figure in figures):
            return []
        if grouped:
            return [
                f"No conditions were given, so the groups together cover all {rows} rows, whatever their kind or "
                "dates. Asked about some of the rows (the current ones, one period), use a group only when it holds "
                "nothing else; otherwise call again with conditions that leave out the others, such as expired rows "
                "and rows another row replaces. Asked for the total of the table, these figures are the answer, those "
                "rows included: call no other."
            ]
        return [
            f"No conditions were given, so these figures cover all {rows} rows, whatever their kind or dates. They "
            "answer only a question about the whole table. When the question means some of the rows (the current ones, "
            "one period), call again with conditions that leave out the others, such as expired rows and rows another "
            "row replaces, before giving any total."
        ]

    async def _noted(
        self, entry: ExtractedTableEntry, columns: list[str], rows: list[Row], counted: list[Row]
    ) -> list[str]:
        """What the figures cannot vouch for. Documents read only in part are shown to the user as a notice too."""
        return [
            *await asyncio.to_thread(ExtractedTableTools._notes, entry, columns, counted),
            *await PartlyReadDocuments.noted(self.context, self._run_context(), entry, columns, rows, counted),
        ]

    @staticmethod
    def _notes(entry: ExtractedTableEntry, columns: list[str], rows: list[Row]) -> list[str]:
        """What the answer must pass on. The Match column is found in the language the table was written in, which a
        turn in another language would not find."""
        t = AgentLocaleHandler(entry.locale)
        notes = []
        if entry.sample:
            notes.append("This table holds only a sample of the selection; its figures are not the selection's.")
        match = t("agent.record_extraction.table.match")
        marked = TableCondition(column=match, operator="equals", value=t("agent.record_extraction.table.match_unsure"))
        unsure = len(TableAggregation.matching(columns, rows, [marked])) if match in columns else 0
        if unsure:
            notes.append(f"{unsure} of the counted rows are marked unsure: they may not meet the user's condition.")
        return notes

    def _thread(self) -> ThreadContext:
        run_context, topic = self.context.run_context, self.context.topic
        if run_context is None or topic is None:
            raise LookupError(_NO_CONVERSATION)
        return ThreadContext.for_topic(run_context.redis, topic)

    def _run_context(self) -> RunContext:
        if self.context.run_context is None:
            raise LookupError(_NO_CONVERSATION)
        return self.context.run_context

    def _agent_id(self) -> str:
        return self.context.agent_config.agent_id
