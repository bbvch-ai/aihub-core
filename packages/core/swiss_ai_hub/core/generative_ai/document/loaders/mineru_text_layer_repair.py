import html
import re
from itertools import count
from typing import ClassVar

from swiss_ai_hub.core.generative_ai.document.loaders.document_intelligence_loader import PAGE_BREAK
from swiss_ai_hub.core.generative_ai.document.loaders.pdf_line_index import PdfLineIndex
from swiss_ai_hub.core.generative_ai.document.loaders.pdf_text_layer import PdfTextLayer


class MineruTextLayerRepair:
    """Puts back what MinerU's model loses in table rows although the PDF holds it as text.

    In a row whose description runs over many lines, the model tends to leave the cells after it empty, so an invoice
    position loses its price and amount. It also mixes up capital I and small l, which look alike: "AI" comes back as
    "Al". Both are taken from the line that opens the row on its own page, and only where that leaves no doubt: another
    page can list the same position with an amount that this table leaves out on purpose. Text outside tables stays as
    read: without a line of its own, a correct "Al" could be changed to an "AI" from elsewhere.
    """

    TABLE: ClassVar[re.Pattern[str]] = re.compile(r"<table>.*?</table>", re.DOTALL)
    ROW: ClassVar[re.Pattern[str]] = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
    CELL: ClassVar[re.Pattern[str]] = re.compile(r"<td>(.*?)</td>", re.DOTALL)
    NUMBER: ClassVar[re.Pattern[str]] = re.compile(r"-?\d[\d.,'’]*")
    # A single cell, such as "Total", is too little to tell a row by.
    CELLS_THAT_IDENTIFY_A_ROW: ClassVar[int] = 2

    @staticmethod
    def repair(markdown: str, text_layer: PdfTextLayer) -> str:
        """Unchanged when the page breaks do not match the PDF's pages: a row's own page is then unknown."""
        pages = markdown.split(PAGE_BREAK)
        if len(pages) != len(text_layer.pages):
            return markdown
        return PAGE_BREAK.join(
            MineruTextLayerRepair._repair_page(page, lines) for page, lines in zip(pages, text_layer.pages, strict=True)
        )

    @staticmethod
    def _repair_page(page: str, lines: list[str]) -> str:
        if not lines:
            return page
        index = PdfLineIndex(lines)
        return MineruTextLayerRepair.TABLE.sub(
            lambda table: MineruTextLayerRepair._repair_table(table.group(0), index), page
        )

    @staticmethod
    def _repair_table(table: str, index: PdfLineIndex) -> str:
        header = MineruTextLayerRepair.ROW.search(table)
        if header is None:
            return table
        columns = MineruTextLayerRepair._cells(header.group(1))
        return MineruTextLayerRepair.ROW.sub(
            lambda row: MineruTextLayerRepair._repair_row(row.group(0), columns, index), table
        )

    @staticmethod
    def _repair_row(row: str, columns: list[str], index: PdfLineIndex) -> str:
        cells = MineruTextLayerRepair._cells(row)
        last_filled = max((position for position, cell in enumerate(cells) if cell), default=-1)
        known = [PdfLineIndex.comparable(cell) for cell in cells[: last_filled + 1] if cell]
        if len(known) < MineruTextLayerRepair.CELLS_THAT_IDENTIFY_A_ROW:
            return row
        lines = index.opening("".join(known))
        empty = [position for position in range(last_filled + 1, min(len(cells), len(columns))) if columns[position]]
        respelled = MineruTextLayerRepair._respelled(row, known, lines)
        return MineruTextLayerRepair._filled(respelled, known, empty, lines) if empty else respelled

    @staticmethod
    def _filled(row: str, known: list[str], empty: list[int], lines: list[list[str]]) -> str:
        readings = {
            tuple(values)
            for line in lines
            if (values := MineruTextLayerRepair._values_after(known, line, len(empty))) is not None
        }
        if len(readings) != 1:
            return row
        values = readings.pop()
        if len(values) != len(empty):
            return row
        by_position = dict(zip(empty, values, strict=True))
        positions = count()

        def filled(cell: re.Match[str]) -> str:
            position = next(positions)
            return f"<td>{html.escape(by_position[position])}</td>" if position in by_position else cell.group(0)

        return MineruTextLayerRepair.CELL.sub(filled, row)

    @staticmethod
    def _values_after(known: list[str], line: list[str], expected: int) -> list[str] | None:
        """What the line holds after the row's own text; None when it is not the row's first line.

        A line of the row without values is a reading too: the PDF then leaves the cells empty itself.

        The row's text is followed as far as it goes, so a word of a widely spaced description is never taken for a
        value: then the values are too many or too few for the empty cells, and the row stays as it is. A quantity can
        read like the description going on ("Hosting", quantity 1, over "1 x 4.00 CHF"), so when exactly one value is
        missing, a number at that point is the value. Other values must follow it: a number that ends the line can as
        well end the description ("Licence 365") of a position the PDF prints no amount for.
        """
        matched = MineruTextLayerRepair._matched_columns("".join(known), line)
        if (
            0 < len(line) - matched == expected - 1
            and matched
            and MineruTextLayerRepair.NUMBER.fullmatch(line[matched - 1])
        ):
            matched -= 1
        read = PdfLineIndex.comparable("".join(line[:matched]))
        return line[matched:] if MineruTextLayerRepair._identifies(read, known[:-1]) else None

    @staticmethod
    def _matched_columns(row_text: str, line: list[str]) -> int:
        read = ""
        for position, column in enumerate(line):
            read += PdfLineIndex.comparable(column)
            if not row_text.startswith(read):
                return position
        return len(line)

    @staticmethod
    def _identifies(read: str, cells_before: list[str]) -> bool:
        """Goes past the given cells and holds a letter: "1" and "2" also open a date or another table's figures."""
        return len(read) > len("".join(cells_before)) and any(character.isalpha() for character in read)

    @staticmethod
    def _respelled(row: str, known: list[str], lines: list[list[str]]) -> str:
        """Takes capital I and small l from the line that opens the row, letter by letter as far as that line goes."""
        spellings: set[str] = set()
        for line in lines:
            matched = line[: MineruTextLayerRepair._matched_columns("".join(known), line)]
            if MineruTextLayerRepair._identifies(PdfLineIndex.comparable("".join(matched)), known[:1]):
                spellings.add("".join("".join(matched).split()))
        longest = max(spellings, key=len, default="")
        if not all(longest.startswith(spelling) for spelling in spellings):
            return row
        letters = iter(longest)

        def respelled(cell: re.Match[str]) -> str:
            nonlocal letters
            text = list(cell.group(1))
            for position, character in enumerate(text):
                if character.isspace():
                    continue
                letter = next(letters, None)
                if letter is None or PdfLineIndex.comparable(letter) != PdfLineIndex.comparable(character):
                    letters = iter("")
                    break
                text[position] = letter
            return f"<td>{''.join(text)}</td>"

        return MineruTextLayerRepair.CELL.sub(respelled, row)

    @staticmethod
    def _cells(row: str) -> list[str]:
        return [html.unescape(cell).strip() for cell in MineruTextLayerRepair.CELL.findall(row)]
