import csv

import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.table_lines import TableLines

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("line", ["| a | b |", "<table>| a | b |", "  | a | b |</table>"])
def test_markdown_rows_are_rows(line: str) -> None:
    assert TableLines("Some text").is_row(line)


@pytest.mark.parametrize("delimiter", [",", ";", "\t"])
def test_lines_of_delimited_text_are_rows(delimiter: str) -> None:
    lines = [delimiter.join(cells) for cells in (["id", "name", "note"], ["1", "Hooli", ""], ["2", "Acme", "x"])]

    table = TableLines("\n".join(lines))

    assert all(table.is_row(line) for line in lines)


def test_a_delimiter_inside_quotes_does_not_make_another_column() -> None:
    assert TableLines('id,amount\n1,"1,000"\n2,"25,000"').is_row('3,"1,250,000"')


@pytest.mark.parametrize(
    ("line", "continues"),
    [
        ("| 7 | Dock | |", False),
        ("|  | | 200.00 |", True),
        ("<table>| | a |", True),
        ("|---|---|", False),
        ("Dock", False),
    ],
)
def test_a_markdown_row_without_a_first_cell_continues_the_item_above(line: str, continues: bool) -> None:
    assert TableLines("Some text").continues_item(line) is continues


def test_a_csv_row_without_a_first_cell_continues_the_item_above() -> None:
    table = TableLines("pos,name,amount\n1,Dock,\n,,200\n2,Cable,")

    assert [table.continues_item(line) for line in ("1,Dock,", ",,200", "no row")] == [False, True, False]


def test_prose_with_commas_is_no_table() -> None:
    lines = ["Dear Ms Muster, thank you.", "We offer cables, docks, and mice.", "Regards"]

    assert not any(TableLines("\n".join(lines)).is_row(line) for line in lines)


def test_a_line_longer_than_the_csv_reader_takes_is_no_row() -> None:
    text = "a,b\n1,2\n3,4\n" + "x," * csv.field_size_limit()

    assert not TableLines(text).is_row(text.splitlines()[-1])
