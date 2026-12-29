import re
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DatePrecision, DateTextParser, NormalizedDate, PeriodTextParser

from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableOperator

_WORD = re.compile(r"[^\W\d_]+")
_QUARTER_WORDS = {"q", "t", "quartal", "trimestre", "er", "e", "ème", *DateTextParser.ITALIAN_QUARTERS}
_DATE_WORDS = {*DateTextParser.MONTHS, *_QUARTER_WORDS}
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?")
_PART = re.compile(r"\d+|[^\W\d_]+")
_NAMING_PARTS = {*DateTextParser.MONTHS, *DateTextParser.ITALIAN_QUARTERS}
# How many numbers and names a single date of each precision is written with: "1. März 2025" takes three.
_PARTS_OF_ONE = {DatePrecision.DAY: 3, DatePrecision.MONTH: 2, DatePrecision.QUARTER: 2, DatePrecision.YEAR: 1}
_BARE_YEAR = re.compile(r"\d{4}")
_PADDED_MONTH = re.compile(r"0\d\.\d{4}")
# Years a document of today names; a column of rates or prices does not end in them cell after cell.
_MONTH_OF_OUR_TIME = re.compile(r"\d{1,2}\.(?:199\d|20[0-4]\d)")
# Longer than any single date is written, so prose in a cell is never searched for one.
_DATE_CHARACTERS = 40
_CELLS_SHOWN = 5


class TableDate:
    """Dates in an extracted table: read from a cell that holds nothing else, and compared by day."""

    @staticmethod
    def parse(cell: str) -> NormalizedDate | None:
        """The days the cell's date or period covers; "Hosting January 2025" is text and stays text, and a date that
        can be read two ways (03/04/2025) is never guessed at. Nor is a range of which only one end is read
        ("Q1-Q3 2025"): taken for the whole period, that end would rule its row out for certain."""
        text = cell.strip()
        if len(text) > _DATE_CHARACTERS:
            return None
        normalized = DateTextParser.normalized(text)
        if any(word not in _DATE_WORDS for word in _WORD.findall(normalized)):
            return None
        held = PeriodTextParser.parse(text)
        return held if held is not None and TableDate._read_whole(normalized, held) else None

    @staticmethod
    def _read_whole(normalized: str, held: NormalizedDate) -> bool:
        """Whether the period accounts for every number and name in the text; a day written twice is one period."""
        parts = [
            part for part in _PART.findall(_TIME.sub(" ", normalized)) if part.isdecimal() or part in _NAMING_PARTS
        ]
        one = _PARTS_OF_ONE[held.precision]
        first, last = (
            ((day.year, day.month) if held.precision == DatePrecision.MONTH else day) for day in (held.start, held.end)
        )
        if held.precision in (DatePrecision.DAY, DatePrecision.MONTH) and first != last:
            return len(parts) <= 2 * one
        return parts == parts[:one] * (len(parts) // one)

    @staticmethod
    def certainly_written(text: Annotated[str, "A value that reads as a number as well as a date"]) -> bool:
        """Whether the text is a date although it reads as a number too: "2025" and "03.2025", which no amount is
        written like, but not "1.9512", which is a rate or a price far more often than a month of the year 9512."""
        return any(pattern.fullmatch(text.strip()) for pattern in (_BARE_YEAR, _PADDED_MONTH))

    @staticmethod
    def is_padded_month(text: str) -> bool:
        return _PADDED_MONTH.fullmatch(text.strip()) is not None

    @staticmethod
    def are_months_of_our_time(texts: list[str]) -> bool:
        """Whether every text is a month such as "3.2025": one alone may be a rate, a whole column of them is not."""
        return all(_MONTH_OF_OUR_TIME.fullmatch(text.strip()) for text in texts)

    @staticmethod
    def meets(
        held: Annotated[NormalizedDate | None, "What the cell holds, read with `parse`"],
        operator: TableOperator,
        bound: NormalizedDate,
    ) -> Annotated[bool | None, "None when the cell holds no certain date, or a period only partly past the bound"]:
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
