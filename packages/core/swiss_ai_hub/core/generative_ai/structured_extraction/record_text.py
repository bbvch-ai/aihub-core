import re
from collections import Counter

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.table_lines import TableLines

_THOUSANDS_SEPARATOR = re.compile(r"(?<=\d)['’,. ](?=\d{3}(?!\d))")
_WORD = re.compile(r"\w+")

Words = frozenset[str]


class RecordText:
    """Finds the values of extracted records in the text they were read from.

    Values are compared by their words, because a model writes them its own way: `1'040.50` comes back as 1040.5 and
    30.11.2026 as 2026-11-30.
    """

    def __init__(self, text: str) -> None:
        table = TableLines(text)
        lines = [line for line in text.splitlines() if line.strip()]
        self._lines = [self.words(line) for line in lines]
        self._rows = [words for line, words in zip(lines, self._lines, strict=True) if table.is_row(line)]
        self._lines_with = Counter(word for words in self._lines for word in words)

    @staticmethod
    def words(value: RecordValue) -> Words:
        """The words of a value. Of a number only the whole part, since its decimals are written in many ways.

        A separator is guessed from the three digits behind it, so `2026 100` is read as one number and `1.250` as 1250.
        A value misread this way is not found in the text, which keeps a record rather than dropping it."""
        if value is None or isinstance(value, bool):
            return frozenset()
        if isinstance(value, int | float):
            return frozenset({str(abs(int(value)))})
        return frozenset(_WORD.findall(_THOUSANDS_SEPARATOR.sub("", value.casefold())))

    def times(self, value: RecordValue) -> int:
        """How often the text can state the value at most: the lines holding its rarest word."""
        return min((self._lines_with[word] for word in self.words(value)), default=0)

    def lines_with(self, values: list[RecordValue]) -> int:
        """How many lines state all of the values."""
        words = self._words_of_all(values)
        return sum(words <= line for line in self._lines) if words else 0

    def has_row_with(self, values: list[RecordValue]) -> bool:
        """Whether one table row states all of the values."""
        words = self._words_of_all(values)
        return bool(words) and any(words <= row for row in self._rows)

    @staticmethod
    def _words_of_all(values: list[RecordValue]) -> Words:
        return frozenset[str]().union(*(RecordText.words(value) for value in values))
