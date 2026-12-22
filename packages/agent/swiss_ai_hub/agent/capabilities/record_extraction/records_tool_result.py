from typing import Annotated

from swiss_ai_hub.core.events.agent import RecordsExtractedEvent

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    READ_EXTRACTED_TABLE_ROWS_TOOL,
)
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_tools import RUN_COMMAND_TOOL
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_workspace import SandboxWorkspace

# The model reads the summary and only enough rows to describe the table: given most of a table, models retype it
# below the one the user is already shown, despite being told not to.
HEAD_CHARACTERS = 1_500


class RecordsToolResult:
    """What a model that chose to extract reads back: the table is shown to the user directly, with the whole of it as
    a file, so the model gets its summary and the first rows, and is told not to retype it."""

    @staticmethod
    def content(
        extracted: RecordsExtractedEvent,
        table_tools: Annotated[
            list[str] | None, "The tools the model may call on this table: the table tools and the code sandbox's."
        ] = None,
    ) -> str:
        summary = f"{extracted.summary}\n\n{extracted.sums}" if extracted.sums else extracted.summary
        if not extracted.table:
            return f"{summary}{RecordsToolResult._left(extracted)}"
        head = RecordsToolResult._head(extracted.table)
        return (
            f"{summary}\n\nThe user already sees the table next to your answer, the first "
            f"{extracted.row_count} of its {extracted.total_row_count} rows, and can download all of them"
            f"{RecordsToolResult._file(extracted)}. Do not write a table or a list of its rows yourself: you see only "
            "its first rows, so anything you write would be incomplete or invented. Say in a few sentences what it "
            "holds and point out anything notable. Never add up or count the first rows below, which are only part "
            f"of the table. {RecordsToolResult._figures(extracted, table_tools or [])}"
            f"{RecordsToolResult._sandbox(extracted, table_tools or [])} Its first rows:\n"
            f"{head}{RecordsToolResult._left(extracted)}"
        )

    @staticmethod
    def _figures(extracted: RecordsExtractedEvent, table_tools: list[str]) -> str:
        """Where a count or a total comes from, and what the rows say: the summary and the sums cover every row, the
        aggregation tool every part of them and the row reader every row's content; without the aggregation, a figure
        the summary does not give is computed in the code sandbox, or left to the file when there is none."""
        whole = (
            "A count of all its rows is the number the summary gives, and a total over all its rows a sum given after "
            "it, which the user does not see. A sum of a column that is no amount or quantity, such as a year or a "
            "number, means nothing: never report it. Where the sums are given per currency or unit, give one total "
            "for each, never one adding them."
        )
        told = [whole]
        if AGGREGATE_EXTRACTED_TABLE_TOOL in table_tools:
            told.append(
                "For a count or a total over only some rows (a product, a size, a period) or per group (a unit, a "
                f"currency, a month), call aggregate_extracted_table with table {extracted.extraction_id}; never "
                "extract again for it."
            )
        elif RUN_COMMAND_TOOL in table_tools:
            told.append(
                "For a count or a total the summary does not give, compute it in code with run_command over the "
                "table's file named below."
            )
        else:
            told.append("When the summary gives no figure for what was asked, say so and point to the file.")
        if READ_EXTRACTED_TABLE_ROWS_TOOL in table_tools:
            told.append(
                "For a question about what the rows say (a summary, a comparison, rows that differ from the others, a "
                "grouping by meaning), read every row with read_extracted_table_rows with table "
                f"{extracted.extraction_id}, only the columns the question needs, and say how many rows your answer "
                "covers; never answer it from the first rows below."
            )
        return " ".join(told)

    @staticmethod
    def _sandbox(extracted: RecordsExtractedEvent, table_tools: list[str]) -> str:
        """The whole table as a file the code can open, for what the table tools cannot compute."""
        if RUN_COMMAND_TOOL not in table_tools or extracted.file is None:
            return ""
        filename = SandboxWorkspace.table_filename(extracted.extraction_id, extracted.file.filename)
        return (
            f" Every row and column of it is also the file {filename} in this conversation's folder of "
            "the code sandbox: for work the table tools cannot do, such as a chart, a computed column or a join with "
            "an attached file, open that file in code with run_command, and never type its rows into a script."
        )

    @staticmethod
    def _file(extracted: RecordsExtractedEvent) -> str:
        return f" as {extracted.file.filename}" if extracted.file else ""

    @staticmethod
    def _left(extracted: RecordsExtractedEvent) -> str:
        """A sample: the user decides whether to extract everything, never the model on its own."""
        if not extracted.awaiting_confirmation:
            return ""
        return (
            "\n\nThis is only a sample of the selection. Ask the user whether to extract every document or to narrow "
            "the request; only when they agree, call extract_records with confirm_sample set to true."
        )

    @staticmethod
    def _head(table: str) -> str:
        lines = [line for line in table.splitlines() if line.startswith("|")]
        kept: list[str] = []
        size = 0
        for line in lines:
            size += len(line) + 1
            if size > HEAD_CHARACTERS:
                kept.append("| … |")
                break
            kept.append(line)
        return "\n".join(kept)
