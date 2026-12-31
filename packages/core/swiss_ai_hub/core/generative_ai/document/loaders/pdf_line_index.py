import re
from typing import Annotated, ClassVar


class PdfLineIndex:
    """Finds the lines of a PDF that can open a table row by their first column, so that a long document's rows are not
    each compared with every line."""

    COLUMN_GAP: ClassVar[re.Pattern[str]] = re.compile(r"\s{2,}")

    def __init__(self, lines: list[str]) -> None:
        self._by_first_column: dict[str, list[list[str]]] = {}
        for line in lines:
            columns = self.COLUMN_GAP.split(line)
            self._by_first_column.setdefault(self.comparable(columns[0]), []).append(columns)
        self._longest = max(map(len, self._by_first_column), default=0)

    def opening(self, row_text: Annotated[str, "The row's text, made comparable"]) -> list[list[str]]:
        """The columns of every line whose first column the row's text starts with."""
        return [
            columns
            for end in range(1, min(len(row_text), self._longest) + 1)
            for columns in self._by_first_column.get(row_text[:end], [])
        ]

    @staticmethod
    def comparable(text: str) -> str:
        """Without spaces, and with capital I read as small l, which MinerU's model mixes up."""
        return "".join(text.split()).replace("I", "l")
