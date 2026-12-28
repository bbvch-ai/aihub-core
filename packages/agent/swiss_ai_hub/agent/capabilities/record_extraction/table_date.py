import re
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DateTextParser, NormalizedDate, PeriodTextParser

from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableOperator

_WORD = re.compile(r"[^\W\d_]+")
_QUARTER_WORDS = {"q", "t", "quartal", "trimestre", "er", "e", "ème", *DateTextParser.ITALIAN_QUARTERS}
_DATE_WORDS = {*DateTextParser.MONTHS, *_QUARTER_WORDS}
# Longer than any single date is written, so prose in a cell is never searched for one.
_DATE_CHARACTERS = 40
_CELLS_SHOWN = 5


class TableDate:
    """Dates in an extracted table: read from a cell that holds nothing else, and compared by day."""

    @staticmethod
    def parse(cell: str) -> NormalizedDate | None:
        """The days the cell's date or period covers; "Hosting January 2025" is text and stays text, and a date that
        can be read two ways (03/04/2025) is never guessed at."""
        text = cell.strip()
        if len(text) > _DATE_CHARACTERS:
            return None
        if any(word not in _DATE_WORDS for word in _WORD.findall(DateTextParser.normalized(text))):
            return None
        return PeriodTextParser.parse(text)

    @staticmethod
    def meets(
        cell: str, operator: TableOperator, bound: NormalizedDate
    ) -> Annotated[bool | None, "None when the cell holds no certain date, or a period only partly past the bound"]:
        held = TableDate.parse(cell)
        if held is None:
            return None
        match operator:
            case "above":
                met, missed = held.start > bound.end, held.end <= bound.end
            case "at_least":
                met, missed = held.start >= bound.start, held.end < bound.start
            case "below":
                met, missed = held.end < bound.start, held.start >= bound.start
            case "at_most":
                met, missed = held.end <= bound.end, held.start > bound.end
            case _:
                raise ValueError(f"{operator} compares no dates.")
        return met if met or missed else None

    @staticmethod
    def left_out(
        columns: list[str], undated: Annotated[list[tuple[int, str]], "The column and cell each row was left out for"]
    ) -> list[str]:
        """Said next to the result: a contract without an end date is missing from the ones running past a day, and
        nothing else tells the model so. It names no date, since four-digit amounts compared with one read as years."""
        cells: dict[int, list[str]] = {}
        for index, cell in undated:
            cells.setdefault(index, []).append(cell.strip())
        return [TableDate._left_out_of(columns[index], held) for index, held in cells.items()]

    @staticmethod
    def _left_out_of(column: str, cells: list[str]) -> str:
        shown = "; ".join(TableDate._shown(cell) for cell in list(dict.fromkeys(cells))[:_CELLS_SHOWN])
        rows, are, they = ("1 row", "is", "it") if len(cells) == 1 else (f"{len(cells)} rows", "are", "they")
        return (
            f"{rows} meeting the other conditions {are} left out: {column} holds nothing there that is certain to "
            f"compare ({shown}). {they.capitalize()} may belong to the answer, so say in it that {they} {are} left out."
        )

    @staticmethod
    def _shown(cell: str) -> str:
        if not cell:
            return "empty"
        return f'"{cell if len(cell) <= _DATE_CHARACTERS else cell[: _DATE_CHARACTERS - 1] + "…"}"'
