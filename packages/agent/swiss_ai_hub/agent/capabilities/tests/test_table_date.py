import time
from datetime import date

import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.table_date import TableDate


@pytest.mark.parametrize(
    ("cell", "days"),
    [
        ("2025-07-01", (date(2025, 7, 1), date(2025, 7, 1))),
        ("2025-07-01 14:03:00", (date(2025, 7, 1), date(2025, 7, 1))),
        (" 28.01.2025 ", (date(2025, 1, 28), date(2025, 1, 28))),
        ("13/07/2025", (date(2025, 7, 13), date(2025, 7, 13))),
        ("1. März 2025", (date(2025, 3, 1), date(2025, 3, 1))),
        ("Juli 2025", (date(2025, 7, 1), date(2025, 7, 31))),
        ("01.07.2025 – 30.09.2025", (date(2025, 7, 1), date(2025, 9, 30))),
        ("28.01.2025 - 28.01.2025", (date(2025, 1, 28), date(2025, 1, 28))),
        ("1.–28.2.2025", (date(2025, 2, 1), date(2025, 2, 28))),
        ("Januar – März 2025", (date(2025, 1, 1), date(2025, 3, 31))),
        ("12.2024 - 02.2025", (date(2024, 12, 1), date(2025, 2, 28))),
        ("Q3 2025", (date(2025, 7, 1), date(2025, 9, 30))),
        ("3. Quartal 2025", (date(2025, 7, 1), date(2025, 9, 30))),
        ("terzo trimestre 2025", (date(2025, 7, 1), date(2025, 9, 30))),
        ("1. Januar 2025 / 1er janvier 2025", (date(2025, 1, 1), date(2025, 1, 1))),
        ("01.02.2025 (2025-02-01)", (date(2025, 2, 1), date(2025, 2, 1))),
        ("1.2.2025 - 01.02.2025", (date(2025, 2, 1), date(2025, 2, 1))),
        ("März 2025 (03.2025)", (date(2025, 3, 1), date(2025, 3, 31))),
        ("01.01.2025 - 31.03.2025 (Q1 2025)", (date(2025, 1, 1), date(2025, 3, 31))),
        ("31.12.2025¹", (date(2025, 12, 31), date(2025, 12, 31))),
        ("31.12.2025 (2)", (date(2025, 12, 31), date(2025, 12, 31))),
        ("31.12.2025 2)", (date(2025, 12, 31), date(2025, 12, 31))),
        ("(31.12.2025)", (date(2025, 12, 31), date(2025, 12, 31))),
    ],
)
def test_a_cell_holding_only_a_date_or_period_is_read(cell: str, days: tuple[date, date]):
    read = TableDate.parse(cell)

    assert read is not None
    assert read.start == days[0]
    assert read.end == days[1]


@pytest.mark.parametrize(
    "cell", ["", "open", "15", "03/04/2025", "31.02.2025", "Hosting January 2025", "paid 01.07.2025", "2025-07-01 " * 9]
)
def test_a_cell_that_is_no_certain_date_is_not_guessed_at(cell: str):
    assert TableDate.parse(cell) is None


@pytest.mark.parametrize(
    "cell",
    [
        "Q1 2025 - Q3 2025",
        "Q1-Q3 2025",
        "primo trimestre 2025 - terzo trimestre 2025",
        "13/12/2024 - 03/04/2025",
        "2024 - 15.03.2025",
        "Q4 2024 - 15.03.2025",
        "01.01.2025 - 15.02.2025 - Q3 2025",
        "01.01. - 31.12.2025/2026",
        "Januar - März 2025, 2026",
        "1.-15.3.2025 / 1.4.",
        "3.3., 10.-12.3.2025",
        "10./11.03.2025",
        "01.03.2025 / 01.04.2025 / 01.05.2025",
        "01.03.2025 (2)(3)",
        "April 2023 / Q4 2023",
        "04.2023, Q4 2023",
    ],
)
def test_a_range_of_which_only_a_part_can_be_read_is_not_taken_for_that_part(cell: str):
    assert TableDate.parse(cell) is None


@pytest.mark.parametrize(
    ("operator", "cell", "meets"),
    [
        ("at_least", "Juli 2025", None),
        ("at_least", "August 2025", True),
        ("at_least", "Juni 2025", False),
        ("above", "Juli 2025", None),
        ("above", "16.07.2025", True),
        ("above", "15.07.2025", False),
        ("below", "Juli 2025", None),
        ("below", "14.07.2025", True),
        ("below", "15.07.2025", False),
        ("at_most", "Juli 2025", None),
        ("at_most", "15.07.2025", True),
        ("at_most", "August 2025", False),
    ],
)
def test_a_period_around_the_day_compared_with_is_undecided(operator: str, cell: str, meets: bool | None):
    bound = TableDate.parse("2025-07-15")

    assert bound is not None
    assert TableDate.meets(TableDate.parse(cell), operator, bound) is meets


def test_an_operator_that_compares_no_dates_is_refused():
    bound = TableDate.parse("2025-07-15")

    assert bound is not None
    with pytest.raises(ValueError, match="contains compares no dates"):
        TableDate.meets(bound, "contains", bound)


def test_the_rows_left_out_are_counted_per_column_with_what_their_cells_hold():
    undated = [(1, ""), (1, "open"), (1, "open"), (2, "x" * 60)]

    assert TableDate.left_out(["Supplier", "From", "Until"], undated) == [
        "3 rows meeting the other conditions are left out: From holds nothing there that is certain to compare "
        '(empty; "open"). They may belong to the answer, so say in it that they are left out.',
        "1 row meeting the other conditions is left out: Until holds nothing there that is certain to compare "
        f'("{"x" * 39}…"). It may belong to the answer, so say in it that it is left out.',
    ]


@pytest.mark.parametrize("cell", [f"1{' ' * 32_000}x", f"{'¹' * 32_000}x"], ids=["spaces", "marks"])
def test_a_very_long_cell_is_turned_down_at_once(cell):
    started = time.perf_counter()

    assert TableDate.parse(cell) is None
    assert time.perf_counter() - started < 0.5
