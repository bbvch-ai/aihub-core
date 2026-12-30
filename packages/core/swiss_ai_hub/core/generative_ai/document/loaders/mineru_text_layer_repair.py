import html
import re
from typing import ClassVar

from swiss_ai_hub.core.generative_ai.document.loaders.pdf_text_layer import PdfTextLayer


class MineruTextLayerRepair:
    """Puts back what MinerU's model loses although the PDF holds it as text.

    In a table row whose description runs over many lines, the model tends to leave the cells after it empty, so an
    invoice position loses its price and amount. It also mixes up capital I and small l, which look alike: "AI" comes
    back as "Al". Both are taken from the PDF's text layer, and only where that leaves no doubt.
    """

    TABLE: ClassVar[re.Pattern[str]] = re.compile(r"<table>.*?</table>", re.DOTALL)
    ROW: ClassVar[re.Pattern[str]] = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
    CELL: ClassVar[re.Pattern[str]] = re.compile(r"<td>(.*?)</td>", re.DOTALL)
    COLUMN_GAP: ClassVar[re.Pattern[str]] = re.compile(r"\s{2,}")
    NUMBER: ClassVar[re.Pattern[str]] = re.compile(r"-?\d[\d.,'’]*")
    WORD: ClassVar[re.Pattern[str]] = re.compile(r"[^\W\d_]+")
    # A single cell, such as "Total", is too little to tell a row by.
    CELLS_THAT_IDENTIFY_A_ROW: ClassVar[int] = 2

    @staticmethod
    def repair(markdown: str, text_layer: PdfTextLayer) -> str:
        if not text_layer.lines:
            return markdown
        filled = MineruTextLayerRepair.TABLE.sub(
            lambda table: MineruTextLayerRepair._fill_table(table.group(0), text_layer.lines), markdown
        )
        return MineruTextLayerRepair._correct_lookalikes(filled, text_layer.lines)

    @staticmethod
    def _fill_table(table: str, lines: list[str]) -> str:
        header = MineruTextLayerRepair.ROW.search(table)
        if header is None:
            return table
        columns = MineruTextLayerRepair._cells(header.group(1))
        return MineruTextLayerRepair.ROW.sub(
            lambda row: MineruTextLayerRepair._fill_row(row.group(0), columns, lines), table
        )

    @staticmethod
    def _fill_row(row: str, columns: list[str], lines: list[str]) -> str:
        cells = MineruTextLayerRepair._cells(row)
        last_filled = max((index for index, cell in enumerate(cells) if cell), default=-1)
        known = [cell for cell in cells[: last_filled + 1] if cell]
        empty = [index for index in range(last_filled + 1, min(len(cells), len(columns))) if columns[index]]
        if len(known) < MineruTextLayerRepair.CELLS_THAT_IDENTIFY_A_ROW or not empty:
            return row
        readings = {
            tuple(values)
            for line in lines
            if (values := MineruTextLayerRepair._values_after(known, line, expected=len(empty)))
        }
        if len(readings) != 1:
            return row
        values = readings.pop()
        if len(values) != len(empty):
            return row
        by_index = dict(zip(empty, values, strict=True))
        position = iter(range(len(cells)))

        def filled(cell: re.Match[str]) -> str:
            index = next(position)
            return f"<td>{html.escape(by_index[index])}</td>" if index in by_index else cell.group(0)

        return MineruTextLayerRepair.CELL.sub(filled, row)

    @staticmethod
    def _values_after(known: list[str], line: str, expected: int) -> list[str]:
        """What the line holds after the row's own text; empty when it is not the row's first line.

        The row's text is followed as far as it goes, so a word of a widely spaced description is never taken for a
        value: then the values are too many or too few for the empty cells, and the row stays as it is. A quantity can
        read like the description going on ("Hosting", quantity 1, over "1 x 4.00 CHF"), so when exactly one value is
        missing, a number at that point is the value.
        """
        row_text = MineruTextLayerRepair._comparable("".join(known))
        needed = len(MineruTextLayerRepair._comparable("".join(known[:-1])))
        parts = MineruTextLayerRepair.COLUMN_GAP.split(line)
        matched, read, before = 0, "", ""
        for part in parts:
            extended = read + MineruTextLayerRepair._comparable(part)
            if not row_text.startswith(extended):
                break
            matched, read, before = matched + 1, extended, read
        if (
            len(parts) - matched == expected - 1
            and matched
            and MineruTextLayerRepair.NUMBER.fullmatch(parts[matched - 1])
        ):
            matched, read = matched - 1, before
        return parts[matched:] if len(read) > needed else []

    @staticmethod
    def _correct_lookalikes(markdown: str, lines: list[str]) -> str:
        words = {word for line in lines for word in MineruTextLayerRepair.WORD.findall(line)}
        spellings: dict[str, set[str]] = {}
        for word in words:
            spellings.setdefault(MineruTextLayerRepair._lookalike(word), set()).add(word)

        def corrected(match: re.Match[str]) -> str:
            word = match.group(0)
            candidates = spellings.get(MineruTextLayerRepair._lookalike(word), set())
            return next(iter(candidates)) if word not in words and len(candidates) == 1 else word

        return MineruTextLayerRepair.WORD.sub(corrected, markdown)

    @staticmethod
    def _cells(row: str) -> list[str]:
        return [html.unescape(cell).strip() for cell in MineruTextLayerRepair.CELL.findall(row)]

    @staticmethod
    def _comparable(text: str) -> str:
        return MineruTextLayerRepair._lookalike("".join(text.split()))

    @staticmethod
    def _lookalike(text: str) -> str:
        return text.replace("I", "l")
