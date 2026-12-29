import re
from datetime import date
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DatePrecision, DateTextParser, NormalizedDate, PeriodTextParser

from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableOperator
from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

_WORD = re.compile(r"[^\W\d_]+")
_QUARTER_WORDS = {"q", "t", "quartal", "trimestre", "er", "e", "ème", *DateTextParser.ITALIAN_QUARTERS}
_DATE_WORDS = {*DateTextParser.MONTHS, *_QUARTER_WORDS}
_TIME = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?")
_PART = re.compile(r"\d+|[^\W\d_]+")
_NUMBER_OF_NAME = {**DateTextParser.MONTHS, **DateTextParser.ITALIAN_QUARTERS}
# "31.12.2025¹" and "31.12.2025 2)": the mark belongs to a note below the table.
_RAISED_DIGITS = "⁰¹²³⁴⁵⁶⁷⁸⁹"
_FOOTNOTE = re.compile(r"[\s(]\d\)$")
_RESTATED = re.compile(r"\s/\s|[()\n;]")
_BARE_YEAR = re.compile(r"\d{4}")
_PADDED_MONTH = re.compile(r"0\d\.\d{4}")
# A month such as "3.2025", which a rate or a price with four decimals is written like too.
_MONTH_OR_DECIMAL = re.compile(r"(\d{1,2})\.(\d{4})")
_CENTURIES_OF_DOCUMENTS = ("19", "20")
# Prices in steps of five cents, "1.2000" and "3.1950", all end in what would be such a year.
_ROUND_DECIMALS = 50
# Longer than any single date is written, so prose in a cell is never searched for one.
_DATE_CHARACTERS = 40
# Checked before the mark is taken off, so no pattern runs over a cell of many thousand characters.
_FOOTNOTE_CHARACTERS = 5
_CELLS_SHOWN = 5


class TableDate:
    """Dates in an extracted table: read from a cell that holds nothing else, and compared by day."""

    @staticmethod
    def parse(cell: str) -> NormalizedDate | None:
        """The days the cell's date or period covers; "Hosting January 2025" is text and stays text, and a date that
        can be read two ways (03/04/2025) is never guessed at. A date written again in another way, "1. März 2025 /
        1er mars 2025", is that date; two different ones are none."""
        text = cell.strip()
        if len(text) > _DATE_CHARACTERS + _FOOTNOTE_CHARACTERS:
            return None
        text = _FOOTNOTE.sub("", text.rstrip(_RAISED_DIGITS)).rstrip()
        if len(text) > _DATE_CHARACTERS:
            return None
        held = TableDate._read_whole(text)
        if held is not None:
            return held
        first, *others = [TableDate._read_whole(part) for part in _RESTATED.split(text) if part.strip()] or [None]
        if first is None or not others:
            return None
        same = all(other is not None and (other.start, other.end) == (first.start, first.end) for other in others)
        return first if same else None

    @staticmethod
    def _read_whole(text: str) -> NormalizedDate | None:
        """The period, unless the text holds a number or name it does not account for. Of "Q1-Q3 2025" only one end is
        read, and taken for the whole period that end would rule its row out for certain."""
        normalized = DateTextParser.normalized(text)
        if any(word not in _DATE_WORDS for word in _WORD.findall(normalized)):
            return None
        held = PeriodTextParser.parse(text)
        if held is None:
            return None
        parts = [
            int(part) if part.isdecimal() else _NUMBER_OF_NAME[part]
            for part in _PART.findall(_TIME.sub(" ", normalized))
            if part.isdecimal() or part in _NUMBER_OF_NAME
        ]
        first, last = (TableDate._numbers(day, held.precision) for day in (held.start, held.end))
        if held.precision == DatePrecision.QUARTER:
            # Read once only: "04.2023, Q4 2023" has the numbers of one quarter written twice.
            return held if TableDate._states(parts, first) else None
        if first == last or held.precision == DatePrecision.YEAR:
            size = len(first)
            stated = [parts[index : index + size] for index in range(0, len(parts), size)]
            return held if stated and all(TableDate._states(numbers, first) for numbers in stated) else None
        # "1.-15.3.2025" leaves out of its first day what the last one states.
        whole = any(
            TableDate._states(parts[size:], last)
            and (TableDate._states(parts[:size], first) or sorted(parts[:size]) == sorted(first[:-1][:size]))
            for size in range(1, len(first) + 1)
        )
        return held if whole else None

    @staticmethod
    def _numbers(day: date, precision: DatePrecision) -> list[int]:
        """The numbers a date of this precision is written with, the year last."""
        match precision:
            case DatePrecision.DAY:
                return [day.day, day.month, day.year]
            case DatePrecision.MONTH:
                return [day.month, day.year]
            case DatePrecision.QUARTER:
                return [(day.month + 2) // 3, day.year]
            case _:
                return [day.year]

    @staticmethod
    def _states(parts: list[int], numbers: list[int]) -> bool:
        *others, year = numbers
        return any(sorted(parts) == sorted([*others, written]) for written in (year, year % 100))

    @staticmethod
    def is_meant(
        value: Annotated[str, "A condition's value that reads as a number as well as a date"],
        cells: Annotated[dict[str, NormalizedDate | None], "What each distinct cell of the column holds"],
    ) -> bool:
        """Whether such a value is a date, which its column tells: one stray number among dates leaves it a date, as
        read as numbers every date would fail the comparison unnoticed, and one stray date among rates makes none of
        them a month. A bare year and "3.2025" say nothing by themselves."""
        held = [cell.strip() for cell, day in cells.items() if day is not None]
        if not held:
            return False
        months = [match for text in (value.strip(), *held) if (match := TableDate._month_or_decimal(text))]
        numbers = sum(day is None and TableNumber.parse(cell) is not None for cell, day in cells.items())
        numbers += sum(not TableDate._is_year_of_a_document(month[2]) for month in months)
        dates = sum(TableNumber.parse(cell) is None for cell in held)
        dates += sum(_PADDED_MONTH.fullmatch(text) is not None for text in (value.strip(), *held))
        if dates or numbers:
            return dates >= numbers
        return TableDate._is_month_among(value.strip(), held, months)

    @staticmethod
    def _is_month_among(value: str, held: list[str], months: list[re.Match[str]]) -> bool:
        """The case in which every text reads both ways. Exchange rates around 1.20 then read as months of one January
        each, whose order is the order of the rates."""
        is_year = _BARE_YEAR.fullmatch(value) is not None
        if not any(TableDate._month_or_decimal(cell) for cell in held):
            return is_year
        if is_year:
            return TableDate._is_year_of_a_document(value)
        return any(int(month[2]) % _ROUND_DECIMALS for month in months)

    @staticmethod
    def _month_or_decimal(text: str) -> re.Match[str] | None:
        return None if _PADDED_MONTH.fullmatch(text) else _MONTH_OR_DECIMAL.fullmatch(text)

    @staticmethod
    def _is_year_of_a_document(year: str) -> bool:
        return year.startswith(_CENTURIES_OF_DOCUMENTS)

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
