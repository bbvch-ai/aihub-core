import csv
import io
import re
from typing import Annotated

# Spreadsheet programs run a cell that starts with one of these as a formula, so a document's text could otherwise
# run code on the reader's machine once the file is opened (CSV injection).
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
# A signed plain number, such as a discount written "-264.00", is no formula in any spreadsheet program, and marking it
# would turn the amount into text the reader cannot add up.
_PLAIN_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
# Excel reads a CSV without a byte order mark as the system's legacy encoding and garbles umlauts.
_BYTE_ORDER_MARK = "\ufeff"


class ExtractedTableCsv:
    """An extracted table as a CSV file that spreadsheet programs open safely and with the right encoding."""

    @staticmethod
    def encode(
        columns: Annotated[list[str], "The header"],
        rows: Annotated[list[list[str | float | int | bool | None]], "The rows, cells in column order"],
    ) -> bytes:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow([ExtractedTableCsv._cell(column) for column in columns])
        writer.writerows([ExtractedTableCsv._cell(value) for value in row] for row in rows)
        return (_BYTE_ORDER_MARK + buffer.getvalue()).encode("utf-8")

    @staticmethod
    def decode(body: Annotated[bytes, "A file `encode` wrote"]) -> tuple[list[str], list[list[str]]]:
        """The header and the rows as the cells' text, with the marks `encode` added for spreadsheets taken off again,
        so code reading the file sees what the document said. A cell the document itself wrote as `'=x` reads back as
        `=x`, since the file cannot tell its quote from a mark; no figure depends on such a cell."""
        reader = csv.reader(io.StringIO(body.decode("utf-8").removeprefix(_BYTE_ORDER_MARK)))
        lines = [[ExtractedTableCsv._unmarked(cell) for cell in line] for line in reader]
        return (lines[0], lines[1:]) if lines else ([], [])

    @staticmethod
    def _unmarked(cell: str) -> str:
        return cell[1:] if cell.startswith("'") and cell[1:].startswith(_FORMULA_STARTS) else cell

    @staticmethod
    def _cell(value: str | float | int | bool | None) -> str:
        if value is None:
            return ""
        text = str(value)
        if isinstance(value, str) and text.startswith(_FORMULA_STARTS) and not _PLAIN_NUMBER.fullmatch(text):
            return f"'{text}"
        return text
