import csv
from collections import Counter

MIN_COLUMNS = 2

# A CSV with a few odd lines, such as a title or a note below the rows, is still a table.
MIN_SHARE_OF_EQUAL_LINES = 0.9

# Two sentences with one comma each are no table; a pattern has to hold over several lines.
MIN_DELIMITED_LINES = 3


class TableLines:
    """Tells which lines of a text are whole table rows: markdown rows, and the lines of delimited text such as CSV.

    A row is complete on its line, so a text can be cut between two rows without cutting a record, unless the second one
    continues the item of the first.
    """

    DELIMITERS = (",", ";", "\t")

    def __init__(self, text: str) -> None:
        self._delimiter, self._columns = self._delimited(text)

    def is_row(self, line: str) -> bool:
        stripped = line.strip().removeprefix("<table>")
        if stripped.startswith("|"):
            return True
        if self._delimiter == "\t":
            # The splitter strips the tabs of empty cells off the ends of a window.
            return self._delimiter in stripped
        return self._delimiter is not None and self._column_count(line, self._delimiter) == self._columns

    def continues_item(self, line: str) -> bool:
        """Whether the row belongs to the item of the row above: its first cell is empty, as when an invoice states the
        position and the name on one row and the amount on a later one."""
        if not self.is_row(line):
            return False
        stripped = line.strip().removeprefix("<table>")
        if stripped.startswith("|"):
            return not stripped[1:].partition("|")[0].strip()
        return not next(csv.reader([line], delimiter=self._delimiter or ","))[0].strip()

    @classmethod
    def _delimited(cls, text: str) -> tuple[str | None, int]:
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) < MIN_DELIMITED_LINES:
            return None, 0
        for delimiter in cls.DELIMITERS:
            columns, count = Counter(cls._column_count(line, delimiter) for line in lines).most_common(1)[0]
            if columns >= MIN_COLUMNS and count >= len(lines) * MIN_SHARE_OF_EQUAL_LINES:
                return delimiter, columns
        return None, 0

    @staticmethod
    def _column_count(line: str, delimiter: str) -> int:
        """Quoted values may hold the delimiter, as in `"1,000"`. A line too long for the reader is no row."""
        if delimiter not in line or len(line) > csv.field_size_limit():
            return 1
        return len(next(csv.reader([line], delimiter=delimiter), []))
