import pytest

from swiss_ai_hub.core.generative_ai.document.loaders.document_intelligence_loader import PAGE_BREAK
from swiss_ai_hub.core.generative_ai.document.loaders.mineru_text_layer_repair import MineruTextLayerRepair
from swiss_ai_hub.core.generative_ai.document.loaders.pdf_text_layer import PdfTextLayer

HEADER = ["Pos.", "ID", "Description", "Qty", "Unit", "Price CHF", "%", "Amount CHF"]
HOSTING = "Hosting on Demand: small server 2.00 x 4.00 CHF = 8.00 CHF"


def table(*rows: list[str]) -> str:
    return "<table>" + "".join(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in rows) + "</table>"


def repaired(markdown: str, *lines: str) -> str:
    return MineruTextLayerRepair.repair(markdown, PdfTextLayer(pages=[list(lines)]))


def test_the_values_after_a_long_description_are_put_back() -> None:
    result = repaired(
        table(HEADER, ["15", "4711", HOSTING, "", "", "", "", ""]),
        "Pos.   ID     Description          Qty   Unit   Price CHF   %   Amount CHF",
        "15     4711   Hosting on Demand:   1     Mt.    16.24       12  14.29",
        "small server",
        "2.00 x 4.00 CHF = 8.00 CHF",
    )

    assert result == table(HEADER, ["15", "4711", HOSTING, "1", "Mt.", "16.24", "12", "14.29"])


def test_a_quantity_that_reads_like_the_description_going_on_is_a_value() -> None:
    result = repaired(
        table(HEADER, ["14", "4712", "Managed Hosting 1 x 37.40 CHF = 37.40 CHF", "", "", "", "", ""]),
        "14   4712   Managed Hosting   1   Mt.   1’761.22   13   1’532.26",
    )

    assert result == table(
        HEADER,
        ["14", "4712", "Managed Hosting 1 x 37.40 CHF = 37.40 CHF", "1", "Mt.", "1’761.22", "13", "1’532.26"],
    )


def test_a_number_ending_the_description_is_not_taken_for_an_amount_the_pdf_leaves_empty() -> None:
    markdown = table(["Pos.", "Description", "Amount"], ["2", "Microsoft Licence 365 included in the package", ""])

    assert repaired(markdown, "2   Microsoft   Licence   365", "included   in   the   package") == markdown


def test_a_surplus_column_without_a_name_stays_empty() -> None:
    result = repaired(
        table([*HEADER, ""], ["15", "4711", HOSTING, "", "", "", "", "", ""]),
        "15     4711   Hosting on Demand:   1     Mt.    16.24       12  14.29",
    )

    assert result == table([*HEADER, ""], ["15", "4711", HOSTING, "1", "Mt.", "16.24", "12", "14.29", ""])


def test_a_single_lost_amount_is_put_back() -> None:
    result = repaired(
        table(HEADER, ["15", "4711", HOSTING, "1", "Mt.", "16.24", "12", ""]),
        "15     4711   Hosting on Demand: small server 2.00 x 4.00 CHF = 8.00 CHF   1   Mt.   16.24   12   14.29",
    )

    assert result == table(HEADER, ["15", "4711", HOSTING, "1", "Mt.", "16.24", "12", "14.29"])


@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(["15   4711   Hosting on Demand:   1   Mt.   16.24   14.29"], id="fewer values than empty cells"),
        pytest.param(["15   4711   Hosting on Demand:"], id="the PDF leaves the cells empty too"),
        pytest.param(["15   4711   Hosting   on   Demand:   Mt.   16.24"], id="a widely spaced description"),
        pytest.param(["15   9999   Hosting on Demand:   1   Mt.   16.24   12   14.29"], id="another row"),
        pytest.param(["15   4711   1   Mt.   16.24   12   14.29"], id="a line without the description"),
        pytest.param(
            [
                "15   4711   Hosting on Demand:   1   Mt.   16.24   12   14.29",
                "15   4711   Hosting on Demand:   1   Mt.   99.00   12   87.12",
            ],
            id="two lines that disagree",
        ),
        pytest.param([], id="a scan without text"),
    ],
)
def test_a_row_the_text_layer_does_not_settle_stays_as_it_is(lines: list[str]) -> None:
    markdown = table(HEADER, ["15", "4711", HOSTING, "", "", "", "", ""])

    assert repaired(markdown, *lines) == markdown


def test_a_row_known_by_one_cell_only_stays_as_it_is() -> None:
    markdown = table(["Item", "Amount"], ["Subtotal", ""])

    assert repaired(markdown, "Subtotal   12.00") == markdown


def test_figures_alone_do_not_identify_a_row() -> None:
    markdown = table(["Pos.", "Qty", "Price", "Amount"], ["1", "2", "", ""])

    assert repaired(markdown, "12   34   56") == markdown


def test_a_misread_capital_i_is_corrected_and_does_not_hide_the_row() -> None:
    result = repaired(
        table(["Pos.", "Description", "Amount"], ["1", "Al on Demand: all models", ""]),
        "1   AI on Demand:   14.29",
    )

    assert result == table(["Pos.", "Description", "Amount"], ["1", "AI on Demand: all models", "14.29"])


def test_a_misread_capital_i_is_corrected_in_a_complete_row() -> None:
    result = repaired(
        table(["Pos.", "Description", "Amount"], ["1", "Al on Demand &amp; more: all models", "14.29"]),
        "1   AI on Demand &   14.29",
    )

    assert result == table(["Pos.", "Description", "Amount"], ["1", "AI on Demand &amp; more: all models", "14.29"])


@pytest.mark.parametrize(
    ("markdown", "line"),
    [
        pytest.param("Il contratto", "Capitolo   II", id="prose on a scanned page"),
        pytest.param(table(["Pos.", "Material"], ["7", "Al 6060"]), "1   AI on Demand", id="a row of a scanned page"),
        pytest.param(table(["Pos.", "Material"], ["7", "Al 6060"]), "7   AI on Demand", id="another row's line"),
    ],
)
def test_a_correct_word_is_not_changed_to_one_from_elsewhere_in_the_pdf(markdown: str, line: str) -> None:
    assert repaired(markdown, line) == markdown


def test_the_spelling_stops_where_the_cell_and_the_line_part() -> None:
    result = repaired(
        table(["Pos.", "Description", "Unit", "Note"], ["1", "Al A&amp;I", "l", "Il"]),
        "1   AI A&I   l   II",
    )

    assert result == table(["Pos.", "Description", "Unit", "Note"], ["1", "AI A&amp;I", "l", "Il"])


def test_a_row_the_pdf_spells_both_ways_stays_as_it_is() -> None:
    markdown = table(["Pos.", "Name"], ["1", "Al Smith"])

    assert repaired(markdown, "1   AI Smith", "1   Al Smith") == markdown


COLUMNS = ["Pos.", "Description", "Amount"]
DETAIL = table(
    COLUMNS, ["1", "Project management", ""], ["1.1", "Planning", "5000.00"], ["1.2", "Reporting", "7000.00"]
)
SUMMARY = table(COLUMNS, ["1", "Project management", "12000.00"])
DETAIL_LINES = ["1   Project management", "1.1   Planning   5000.00", "1.2   Reporting   7000.00"]
SUMMARY_LINES = ["1   Project management   12000.00"]


@pytest.mark.parametrize(
    ("markdown", "pages"),
    [
        pytest.param([DETAIL, SUMMARY], [DETAIL_LINES, SUMMARY_LINES], id="a summary on another page"),
        pytest.param([DETAIL, SUMMARY], [[], SUMMARY_LINES], id="a scanned page before a native one"),
        pytest.param([DETAIL + SUMMARY], [DETAIL_LINES + SUMMARY_LINES], id="a summary on the same page"),
        pytest.param([DETAIL], [[], SUMMARY_LINES], id="page breaks that do not match the pages"),
    ],
)
def test_an_amount_the_pdf_leaves_empty_is_not_taken_from_a_summary(
    markdown: list[str], pages: list[list[str]]
) -> None:
    text = PAGE_BREAK.join(markdown)

    assert MineruTextLayerRepair.repair(text, PdfTextLayer(pages=pages)) == text


def test_rows_alike_on_two_pages_each_take_the_amount_of_their_own_page() -> None:
    lost = table(COLUMNS, ["1", "Project management", ""])

    result = MineruTextLayerRepair.repair(
        f"{lost}\n\n{PAGE_BREAK}\n\n{lost}",
        PdfTextLayer(pages=[["1   Project management   5000.00"], ["1   Project management   7000.00"]]),
    )

    assert result == (
        f"{table(COLUMNS, ['1', 'Project management', '5000.00'])}\n\n{PAGE_BREAK}\n\n"
        f"{table(COLUMNS, ['1', 'Project management', '7000.00'])}"
    )
