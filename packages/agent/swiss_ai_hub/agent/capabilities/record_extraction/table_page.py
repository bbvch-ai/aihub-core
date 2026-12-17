import csv
import io
from typing import Annotated, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import Row

ROW_NUMBER_COLUMN = "row"
_CUT = "…"


class TablePage(BaseModel):
    """Consecutive rows of a table as CSV, numbered as the stored table numbers them, so an answer can name the rows it
    speaks of and the model knows where to go on."""

    text: Annotated[str, Field(description="The header and the rows, as CSV.")]
    first: Annotated[int, Field(description="The first row's position among the rows read, from 1.")]
    last: Annotated[int, Field(description="The last row's position among the rows read; first - 1 when empty.")]
    cut: Annotated[bool, Field(description="Whether a row longer than the page had its cells shortened.")] = False

    @classmethod
    def of(
        cls,
        header: Annotated[list[str], "The columns shown"],
        rows: Annotated[list[tuple[int, Row]], "Each row with its number in the stored table, cells as in header"],
        first: Annotated[int, "The position, from 1, of the first row to show"],
        characters: Annotated[int, "How long the page may be"],
    ) -> Self:
        """As many rows from `first` on as fit. A row that does not fit alone is still shown, its cells cut to fit,
        so a page always moves on."""
        lines = [cls._line([ROW_NUMBER_COLUMN, *header])]
        size = len(lines[0])
        last = first - 1
        cut = False
        for number, cells in rows[first - 1 :]:
            line = cls._line([str(number), *cells])
            if size + len(line) > characters:
                if last < first:
                    lines.append(cls._line([str(number), *cls._shortened(cells, characters - size)]))
                    last, cut = first, True
                break
            lines.append(line)
            size += len(line)
            last += 1
        return cls(text="".join(lines), first=first, last=last, cut=cut)

    @property
    def size(self) -> int:
        return len(self.text)

    @staticmethod
    def _line(cells: list[str]) -> str:
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerow(cells)
        return buffer.getvalue()

    @staticmethod
    def _shortened(cells: list[str], characters: int) -> list[str]:
        share = max(characters // max(len(cells), 1) - len(_CUT), 1)
        return [cell if len(cell) <= share else cell[:share] + _CUT for cell in cells]
