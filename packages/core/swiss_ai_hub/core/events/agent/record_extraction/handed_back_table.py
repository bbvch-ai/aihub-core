import json
from typing import Annotated, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.core.events.agent.record_extraction.records_extracted_event import RecordsExtractedEvent
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_file import ExtractedTableFile
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_markup import ExtractedTableMarkup

# The answer text of the stop event already holds the whole preview, and the completion that carries the stop event
# holds it again: a second full preview here pushed that event towards the broker's limit. The asking run shows these
# rows and offers the file for the rest.
PREVIEW_BYTES = 30_000


class HandedBackTable(BaseModel):
    """
    The table a run extracted, handed to the run that asked it as a tool, next to its answer text.

    The asking run keeps it as if it had extracted the table itself: its model reads the summary and the first rows,
    its aggregation tool computes over the stored file, and its user sees the preview with the file to download. Every
    row stays in object storage; this carries the reference and the preview the extraction already made.
    """

    extraction_id: Annotated[str, Field(description="The extraction that made the table.")]
    columns: Annotated[list[str], Field(description="The table's columns, the source columns first.")] = []
    table: Annotated[str, Field(description="The first rows as a markdown table, as the extraction previewed them.")]
    file: Annotated[ExtractedTableFile, Field(description="The whole table as a CSV file.")]
    summary: Annotated[str, Field(description="The extraction's summary: what was read, found, left out and why.")]
    sums: Annotated[str, Field(description="The sum of every numeric column over all rows, for a model only.")] = ""
    unit_columns: Annotated[
        list[str], Field(description="The columns naming the currency or unit, when the rows hold several of them.")
    ] = []
    file_count: Annotated[int, Field(description="Documents extracted from.", ge=0)] = 0
    row_count: Annotated[int, Field(description="Rows in the preview.", ge=0)] = 0
    total_row_count: Annotated[int, Field(description="Rows in the file.", ge=0)] = 0
    sample: Annotated[bool, Field(description="Whether the table holds only a sample of the selection.")] = False
    matches_may_be_missing: Annotated[
        bool, Field(description="Whether wanted documents may be among those left out by a recorded name.")
    ] = False

    @classmethod
    def of(cls, extracted: RecordsExtractedEvent) -> Self | None:
        """The table to hand back; none when the extraction stored no file, which leaves nothing to compute over."""
        if extracted.file is None:
            return None
        table, rows = HandedBackTable._within_bytes(extracted.table, extracted.row_count)
        return cls(
            extraction_id=extracted.extraction_id,
            columns=extracted.columns,
            table=table,
            file=extracted.file,
            summary=extracted.summary,
            sums=extracted.sums,
            unit_columns=extracted.unit_columns,
            file_count=extracted.file_count,
            row_count=rows,
            total_row_count=extracted.total_row_count,
            sample=extracted.sample,
            matches_may_be_missing=extracted.matches_may_be_missing,
        )

    @staticmethod
    def _within_bytes(table: str, rows: int) -> tuple[str, int]:
        """The preview's first rows within `PREVIEW_BYTES` as events serialize them, marked again with how many it
        keeps; at least one row whenever there is one, since the extraction already capped every cell."""
        lines = [line for line in table.splitlines() if line.startswith("|")]
        header, body = lines[:2], lines[2:]
        size = sum(HandedBackTable._serialized_bytes(line) for line in header)
        kept: list[str] = []
        for line in body:
            size += HandedBackTable._serialized_bytes(line)
            if kept and size > PREVIEW_BYTES:
                break
            kept.append(line)
        if len(kept) == len(body):
            return table, rows
        return ExtractedTableMarkup.wrap("\n".join([*header, *kept]), len(kept)), len(kept)

    @staticmethod
    def _serialized_bytes(line: str) -> int:
        return len(json.dumps(line)) + 1

    def to_extracted(
        self, tool_call_id: Annotated[str, "The asking run's tool call the table answers"]
    ) -> RecordsExtractedEvent:
        """The table as the asking run's own extraction result, so chat clients show it under that tool call."""
        return RecordsExtractedEvent(
            extraction_id=self.extraction_id,
            columns=self.columns,
            table=self.table,
            file=self.file,
            summary=self.summary,
            sums=self.sums,
            unit_columns=self.unit_columns,
            file_count=self.file_count,
            row_count=self.row_count,
            total_row_count=self.total_row_count,
            sample=self.sample,
            matches_may_be_missing=self.matches_may_be_missing,
            tool_call_id=tool_call_id,
        )
