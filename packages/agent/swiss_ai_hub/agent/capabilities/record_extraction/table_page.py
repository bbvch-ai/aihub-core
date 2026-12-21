import csv
import io
from collections.abc import Callable
from typing import Annotated, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import Row
from swiss_ai_hub.agent.capabilities.web_fetch.web_fetch_config import CHARACTERS_PER_TOKEN

ROW_NUMBER_COLUMN = "row"
_CUT = "…"
_SHORTEST_CELL = 2
# A page sized by characters is counted and shrunk until its tokens fit; each try aims a little under the budget.
_FIT_ATTEMPTS = 8
_FIT_MARGIN = 0.97


class TablePage(BaseModel):
    """Consecutive rows of a table as CSV, numbered as the stored table numbers them, so an answer can name the rows it
    speaks of and the model knows where to go on."""

    text: Annotated[str, Field(description="The header and the rows, as CSV.")]
    first: Annotated[int, Field(description="The first row's position among the rows read, from 1.")]
    last: Annotated[int, Field(description="The last row's position among the rows read; first - 1 when empty.")]
    cut: Annotated[bool, Field(description="Whether a row longer than the page had its cells shortened.")] = False
    tokens: Annotated[int, Field(description="The page's tokens, once `fitted` counted them.")] = 0

    @classmethod
    def fitted(
        cls,
        header: Annotated[list[str], "The columns shown"],
        rows: Annotated[list[tuple[int, Row]], "Each row with its number in the stored table, cells as in header"],
        first: Annotated[int, "The position, from 1, of the first row to show"],
        tokens: Annotated[int, "How many tokens the page may take"],
        counter: Annotated[Callable[[str], list[int]], "The tokenizer the loop caps a result with"],
    ) -> Self:
        """As many rows from `first` on as fit `tokens` as the model counts them; a page that cannot fit even its
        header and one shortened row is returned as it is, for the caller to refuse."""
        characters = tokens * CHARACTERS_PER_TOKEN
        page = cls.of(header, rows, first, characters)
        for _ in range(_FIT_ATTEMPTS):
            counted = len(counter(page.text))
            page = page.model_copy(update={"tokens": counted})
            if counted <= tokens or characters <= 1:
                return page
            characters = max(min(int(characters * tokens / counted * _FIT_MARGIN), characters - 1), 1)
            page = cls.of(header, rows, first, characters)
        return page.model_copy(update={"tokens": len(counter(page.text))})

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
                    lines.append(cls._shortened_line(str(number), cells, characters - size))
                    last, cut = first, True
                break
            lines.append(line)
            size += len(line)
            last += 1
        return cls(text="".join(lines), first=first, last=last, cut=cut)

    @classmethod
    def starts(
        cls,
        header: Annotated[list[str], "The columns shown"],
        rows: Annotated[list[tuple[int, Row]], "Each row with its number in the stored table, cells as in header"],
        first: Annotated[int, "The position, from 1, of the first page's first row"],
        tokens: Annotated[int, "How many tokens a page may take"],
        room: Annotated[int, "How many tokens the pages may take together"],
        most: Annotated[int, "How many pages to name at most"],
        counter: Annotated[Callable[[str], list[int]], "The tokenizer the loop caps a result with"],
    ) -> list[int]:
        """Where the pages from `first` on start, as long as they fit `room` whole: a page is cut the same way
        whichever call reads it, so these are the `first_row`s that read them."""
        found: list[int] = []
        while first <= len(rows) and len(found) < most:
            page = cls.fitted(header, rows, first, tokens, counter)
            if page.tokens > room:
                break
            found.append(first)
            room -= page.tokens
            first = page.last + 1
        return found

    @staticmethod
    def _line(cells: list[str]) -> str:
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerow(cells)
        return buffer.getvalue()

    @classmethod
    def _shortened_line(cls, number: str, cells: list[str], characters: int) -> str:
        """Cells cut until the written line fits: commas, the row number and CSV quoting, which doubles every quote
        mark, count too. A line that cannot fit even with every cell at its shortest is returned at that."""
        share = max(characters // max(len(cells), 1), _SHORTEST_CELL)
        while True:
            line = cls._line([number, *(cell if len(cell) <= share else cell[: share - 1] + _CUT for cell in cells)])
            overflow = len(line) - characters
            if overflow <= 0 or share == _SHORTEST_CELL:
                return line
            share = max(share - max(overflow // max(len(cells), 1), 1), _SHORTEST_CELL)
