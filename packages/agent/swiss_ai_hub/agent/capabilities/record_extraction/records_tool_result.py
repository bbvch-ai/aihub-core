from typing import Annotated

from swiss_ai_hub.core.events.agent import RecordsExtractedEvent

from swiss_ai_hub.agent.capabilities.record_extraction.discounted_amounts import DiscountedAmounts
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    READ_EXTRACTED_TABLE_ROWS_TOOL,
)
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_tools import RUN_COMMAND_TOOL
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_workspace import SandboxWorkspace

# The model reads the summary and only enough rows to describe the table: given most of a table, models retype it
# below the one the user is already shown, despite being told not to.
HEAD_CHARACTERS = 1_500
# Stands right after the sums: a model told the same further down still gave them as the total of the current contracts.
SUMS_COVER = (
    "These sums count every row of the table, also expired rows, rows another row replaces and rows the question does "
    "not mean. They are not the total of the current ones or of any other part, and no such total can be computed "
    "here: asked for one, say that it was not computed and point to the file. Give these sums only for a question "
    "about the whole table, and say that they cover all its rows."
)
# Kept with the result for later turns, whose conversation holds the user's message as first written.
CHANGED_IN_FORM = (
    "The user changed the request in the request form: this result is for the request as understood here, not for the "
    "one you passed."
)
# An empty folder the user had named was reported as "there are no 2025 invoices in the system".
NO_TABLE_FOR_THE_CHANGE = (
    "It gave no table: tell the user so, with the reason given here, name the place and the condition it was for, and "
    "ask how to go on. Nothing outside that place and condition was looked at, so never say that there are no such "
    "documents."
)
# Stands last in the result: right after the summary, gemma-4 never passed it on and answered with the sum alone.
MATCHES_MAY_BE_MISSING = (
    "**Matching documents may be missing, as the summary says.** Your answer must end with a sentence telling the user "
    "so, with the number of documents left out and the reason the summary gives, even when you answer with a single "
    "figure. Never call the table, a count or a total complete."
)


class RecordsToolResult:
    """What a model that chose to extract reads back: the table is shown to the user directly, with the whole of it as
    a file, so the model gets its summary and the first rows, and is told not to retype it."""

    @staticmethod
    def content(
        extracted: RecordsExtractedEvent,
        table_tools: Annotated[
            list[str] | None, "The tools the model may call on this table: the table tools and the code sandbox's."
        ] = None,
        changed_in_form: Annotated[bool, "Whether the user corrected or dropped a part of the call's request."] = False,
    ) -> str:
        tools = table_tools or []
        given = extracted.sums and not RecordsToolResult._computes(extracted, tools)
        summary = (
            f"{extracted.summary}\n\n{extracted.sums}\n{SUMS_COVER}"
            if given
            else f"{extracted.summary}{RecordsToolResult._units(extracted)}"
        )
        summary += RecordsToolResult._discounted(extracted)
        if not extracted.table:
            answer = RecordsToolResult.without_table_after_a_change(summary) if changed_in_form else summary
            return f"{answer}{RecordsToolResult._left(extracted)}{RecordsToolResult._missing(extracted)}"
        head = RecordsToolResult._head(extracted.table)
        changed = f"\n\n{CHANGED_IN_FORM}" if changed_in_form else ""
        return (
            f"{summary}\n\nThe user already sees the table next to your answer, the first "
            f"{extracted.row_count} of its {extracted.total_row_count} rows, and can download all of them"
            f"{RecordsToolResult._file(extracted)}. Do not write a table or a list of its rows yourself: you see only "
            "its first rows, so anything you write would be incomplete or invented. Say in a few sentences what it "
            "holds and point out anything notable. Never add up or count the first rows below, which are only part "
            f"of the table. {RecordsToolResult._figures(extracted, tools)}"
            f"{RecordsToolResult._sandbox(extracted, tools)} Its first rows:\n"
            f"{head}{changed}{RecordsToolResult._left(extracted)}{RecordsToolResult._missing(extracted)}"
        )

    @staticmethod
    def without_table_after_a_change(reason: str) -> str:
        """A changed request that gave no table: the user learns the reason only from the model."""
        return f"{reason}\n\n{CHANGED_IN_FORM} {NO_TABLE_FOR_THE_CHANGE}"

    @staticmethod
    def _computes(extracted: RecordsExtractedEvent, table_tools: list[str]) -> bool:
        """Whether the model can compute a total itself. It is then given no ready-made one: a sum over all rows,
        expired contracts included, was quoted as the total of the current ones."""
        in_sandbox = RUN_COMMAND_TOOL in table_tools and extracted.file is not None
        return AGGREGATE_EXTRACTED_TABLE_TOOL in table_tools or in_sandbox

    @staticmethod
    def _units(extracted: RecordsExtractedEvent) -> str:
        """Said where the sums would name each currency: with only the first rows to read, all in CHF, a model added
        the EUR rows to them and reported the revenue of both as one figure."""
        if not extracted.unit_columns:
            return ""
        return (
            f"\n\n**The rows hold several currencies or units ({', '.join(extracted.unit_columns)}), so there is no "
            "overall total, change or percentage.** A figure over all rows adds amounts such as CHF and EUR and is "
            "wrong, also when it is called combined. In code, group by that column first; in the answer, give every "
            "total, change and percentage once per currency or unit, side by side, and no figure for all together."
        )

    @staticmethod
    def _discounted(extracted: RecordsExtractedEvent) -> str:
        """Said with the table whose columns it names: told only in its instructions, a model compared a usage overview
        with the amount after discount and reported the discount of every month as a deviation."""
        shown = [column for column in extracted.columns if f"| {column} |" in extracted.table.partition("---")[0]]
        amounts = DiscountedAmounts.among(shown)
        if amounts is None:
            return ""
        before, after = shown[amounts.before], shown[amounts.after]
        told = (
            f"\n\n**Each amount stands in this table twice, as {before} and as {after}.** To check amounts from "
            f"elsewhere, such as an overview or a contract, against it, compute the difference to both columns. The "
            "column with the smaller differences is the same kind of amount: report only the differences to that one, "
            "and name the column."
        )
        if amounts.rate is None:
            return told
        return (
            f"{told} An empty {before} is no deviation: the document prints none, or it was left out as contradictory. "
            f"Where you need it, it follows from {after} and {shown[amounts.rate]}."
        )

    @staticmethod
    def _figures(extracted: RecordsExtractedEvent, table_tools: list[str]) -> str:
        """Where a count or a total comes from, and what the rows say: the aggregation tool or the code sandbox
        computes it over exactly the rows asked about; without either, the sums over all rows are what there is."""
        told: list[str] = []
        if RecordsToolResult._computes(extracted, table_tools):
            told.append(
                "The number of all its rows is in the summary; no total has been computed. Any total you state, in "
                "this answer or a later one, must come from a computation over exactly the rows the question is "
                "about. Asked about the whole table (the sum of all fees in the table), add every row, leave none "
                "out, and only mention that expired or replaced rows are included. Asked about some of it, such as "
                "the current contracts, first leave out the rows it does not mean, such as expired ones. Then look "
                "for rows about the same thing, such as one contract number twice: where one replaces the other, "
                "such as an amendment with a new price, leave out the replaced row before adding, not only in your "
                "list; where they add up, such as the lines of one invoice or two contracts of one customer, keep "
                "them all. Give one total for each currency or unit, never one adding them."
            )
        if AGGREGATE_EXTRACTED_TABLE_TOOL in table_tools:
            told.append(
                "For any total, over all rows or only some (a product, a size, a period), for a count over some rows, "
                "and for figures per group (a unit, a currency, a month), call aggregate_extracted_table with table "
                f"{extracted.extraction_id}; never extract again for it."
            )
        elif RecordsToolResult._computes(extracted, table_tools):
            told.append(
                "For any total, and for a count the summary does not give, compute it in code with run_command over "
                "the table's file named below."
            )
        else:
            told.append(
                "The number of all its rows is in the summary. A sum of a column that is no amount or quantity, such "
                "as a year or a number, means nothing: never report it. Where the sums are given per currency or unit, "
                "give one total for each, never one adding them. When the summary gives no figure for what was asked, "
                "say so and point to the file."
            )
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
    def _missing(extracted: RecordsExtractedEvent) -> str:
        return f"\n\n{MATCHES_MAY_BE_MISSING}" if extracted.matches_may_be_missing else ""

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
