"""An extracted table's rows sort by one column as a reader expects: numbers and dates by value, text without regard to
case or accents, blank cells last, and equal values in the order they came."""

import pytest
from swiss_ai_hub.core.generative_ai import RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.extraction_row_order import ExtractionRowOrder


def _sorted(*values: RecordValue) -> list[RecordValue]:
    return [row[0] for row in ExtractionRowOrder.by_column([[value] for value in values], 0)]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        pytest.param([10, 2, 1.5, -3], [-3, 1.5, 2, 10], id="numbers"),
        pytest.param(["10", "2", "1.5"], ["1.5", "2", "10"], id="numbers-as-text"),
        pytest.param(["hooli", "Acme", "Émile", "Zeta"], ["Acme", "Émile", "hooli", "Zeta"], id="text"),
        pytest.param(["2025-10-01", "2024-12-31"], ["2024-12-31", "2025-10-01"], id="iso-dates"),
        pytest.param(
            ["3. Februar 2025", "31.12.2024", "January 5, 2025", "2025-01-02"],
            ["31.12.2024", "2025-01-02", "January 5, 2025", "3. Februar 2025"],
            id="dates-as-printed",
        ),
        pytest.param(
            [
                "Q3 2025",
                "1. Quartal 2025",
                "T4 2024",
                "2e trimestre 2025",
                "3ème trimestre 2024",
                "quarto trimestre 2025",
            ],
            [
                "3ème trimestre 2024",
                "T4 2024",
                "1. Quartal 2025",
                "2e trimestre 2025",
                "Q3 2025",
                "quarto trimestre 2025",
            ],
            id="quarters",
        ),
        pytest.param([True, False], [False, True], id="booleans"),
    ],
)
def test_values_sort_by_what_they_mean(values: list[RecordValue], expected: list[RecordValue]):
    assert _sorted(*values) == expected


def test_blank_cells_come_last_in_the_order_they_came():
    assert _sorted(None, "b", " ", "a", "") == ["a", "b", None, " ", ""]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        pytest.param([10, "n/a", 2, None], [2, 10, "n/a", None], id="amounts"),
        pytest.param(
            ["2025-10-01", "03/04/2025", "2024-01-01"], ["2024-01-01", "2025-10-01", "03/04/2025"], id="dates"
        ),
    ],
)
def test_a_value_that_cannot_be_read_follows_the_ones_that_can(values: list[RecordValue], expected: list[RecordValue]):
    assert _sorted(*values) == expected


def test_text_that_mentions_a_date_sorts_as_text():
    values = ["Support January 2024", "Hosting March 2025", "Backup May 2025"]

    assert _sorted(*values) == ["Backup May 2025", "Hosting March 2025", "Support January 2024"]


def test_names_with_a_few_numbers_among_them_sort_as_text():
    assert _sorted("Zeta", "3", "Acme", "20") == ["20", "3", "Acme", "Zeta"]


def test_rows_with_equal_values_keep_their_order_and_no_row_is_lost():
    rows: list[list[RecordValue]] = [["Hooli", 1], ["Acme", 2], ["HOOLI", 3], ["Acme", 4], [None, 5]]

    assert ExtractionRowOrder.by_column(rows, 0) == [["Acme", 2], ["Acme", 4], ["Hooli", 1], ["HOOLI", 3], [None, 5]]


def test_no_rows_sort_to_no_rows():
    assert ExtractionRowOrder.by_column([], 0) == []
