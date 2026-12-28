import re
from collections.abc import Callable
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DateTextParser, RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import TableAggregation
from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

type _SortKey = tuple[int, float, str]

_READ, _TEXT, _BLANK = range(3)
_WORD = re.compile(r"[^\W\d_]+")
_QUARTER_WORDS = {"q", "t", "quartal", "trimestre", "er", "e", "ème", *DateTextParser.ITALIAN_QUARTERS}
_DATE_WORDS = {*DateTextParser.MONTHS, *_QUARTER_WORDS}
# Longer than any single date is written, so prose in a cell is never searched for one.
_DATE_CHARACTERS = 40


class ExtractionRowOrder:
    """Sorts a table's rows by one column, as a reader expects it: numbers and dates by value, text without regard to
    case or accents, blank cells last.

    What the column holds is decided for the column and not per cell, so one "n/a" among amounts, or one date no
    parser can read, does not turn the others into text. Such cells follow the ones that could be read.
    """

    @staticmethod
    def by_column(
        rows: Annotated[list[list[RecordValue]], "Rows with equal values keep the order they come in"],
        column: Annotated[int, "The column's position in each row"],
    ) -> list[list[RecordValue]]:
        texts = {ExtractionRowOrder._text(row[column]) for row in rows} - {""}
        keys = ExtractionRowOrder._keys(texts)
        return sorted(rows, key=lambda row: keys[ExtractionRowOrder._text(row[column])])

    @staticmethod
    def _keys(texts: set[str]) -> dict[str, _SortKey]:
        read = ExtractionRowOrder._values(texts, TableNumber.parse) or ExtractionRowOrder._values(
            texts, ExtractionRowOrder._day
        )
        keys: dict[str, _SortKey] = {
            text: (_READ, read[text], "") if text in read else (_TEXT, 0, TableAggregation.folded(text))
            for text in texts
        }
        return {**keys, "": (_BLANK, 0, "")}

    @staticmethod
    def _values(texts: set[str], parse: Callable[[str], float | None]) -> dict[str, float]:
        """What `parse` reads of the column's distinct values; nothing unless it reads more than half of them."""
        read = {text: value for text in texts if (value := parse(text)) is not None}
        return read if 2 * len(read) > len(texts) else {}

    @staticmethod
    def _day(text: str) -> float | None:
        """The day a cell that holds only a date stands for; "Hosting January 2025" is text and stays text."""
        if len(text) > _DATE_CHARACTERS:
            return None
        if any(word not in _DATE_WORDS for word in _WORD.findall(DateTextParser.normalized(text))):
            return None
        parsed = DateTextParser.parse(text)
        return parsed.start.toordinal() if parsed is not None else None

    @staticmethod
    def _text(value: RecordValue) -> str:
        return "" if value is None else str(value).strip()
