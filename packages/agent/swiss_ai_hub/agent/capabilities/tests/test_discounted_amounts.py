"""The amount before discount against its own discount: which columns are such a pair, and which figures contradict."""

import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.discounted_amounts import DiscountedAmounts

COLUMNS = ["Path", "Amount before discount", "Discount percentage", "Amount after discount"]


def _contradiction(before: object, rate: object, after: object) -> str | None:
    amounts = DiscountedAmounts.among(COLUMNS)
    assert amounts is not None
    return amounts.contradiction(["a.pdf", before, rate, after])


@pytest.mark.parametrize(
    "columns",
    [
        ["Amount before discount", "Discount percentage", "Amount after discount"],
        ["Gross amount before discount", "Discount percent", "Net amount after discount"],
        ["Line amount before discount", "Applied discount rate", "Line amount after discount"],
        ["Net amount before discount", "Discount percent", "Net amount after discount"],
        [
            "Amount before discount",
            "Discount percentage",
            "Amount after discount",
            "Amount before discount currency",
            "Amount after discount currency",
        ],
    ],
)
def test_the_two_amounts_and_their_rate_are_found(columns: list[str]):
    assert DiscountedAmounts.among(columns) == DiscountedAmounts(before=0, rate=1, after=2)


@pytest.mark.parametrize(
    "columns",
    [
        ["Unit price before discount", "Discount percent", "Amount after discount"],
        ["Total before discount", "Discount percent", "Total after discount"],
        ["Net amount before discount", "Discount percent", "Gross amount after discount"],
        ["Gross amount", "Vat rate", "Net amount"],
        ["Amount before tax", "Discount percent", "Amount after tax"],
        ["Fee before discount", "Fee after discount", "Price before discount", "Price after discount"],
        ["Amount"],
        [],
    ],
)
def test_columns_that_are_no_such_pair_are_left_alone(columns: list[str]):
    assert DiscountedAmounts.among(columns) is None


@pytest.mark.parametrize(
    "columns",
    [
        ["Amount before discount", "Discount", "Amount after discount"],
        ["Amount before discount", "Discount percent", "Amount after discount", "Volume discount rate"],
    ],
)
def test_without_one_clear_rate_nothing_is_judged(columns: list[str]):
    amounts = DiscountedAmounts.among(columns)

    assert amounts is not None
    assert amounts.contradiction([145.08, 20.0, 145.08, 5.0]) is None


@pytest.mark.parametrize(
    ("before", "rate", "after", "figures"),
    [
        (145.08, 20.0, 145.08, "145.08 − 20 % ≠ 145.08"),
        (195.0, 20.0, 152.88, "195 − 20 % ≠ 152.88"),
        ("57.63", "13", "1474.04", "57.63 − 13 % ≠ 1474.04"),
        (100, 0, 80, "100 − 0 % ≠ 80"),
        (100, 0.2, 97, "100 − 0.2 % ≠ 97"),
        (0, 20, 50, "0 − 20 % ≠ 50"),
        (145.08, "20 %", 145.08, "145.08 − 20 % ≠ 145.08"),
        (100, 5, 105, "100 − 5 % ≠ 105"),
    ],
)
def test_an_amount_its_discount_contradicts_is_named(before: object, rate: object, after: object, figures: str):
    assert _contradiction(before, rate, after) == figures


@pytest.mark.parametrize(
    ("before", "rate", "after"),
    [
        (181.35, 20.0, 145.08),
        (181.35, 0.2, 145.08),
        (181.35, -20, 145.08),
        (100, -5, 105),
        (-181.35, 20, -145.08),
        (99.99, 33, 66.66),
        (2.35, 20, 1.9),
        (400.0, 0.0, 400.0),
        (0.0, 12, 0.0),
        (None, 20.0, 145.08),
        (145.08, None, 145.08),
        (145.08, 20.0, None),
        (181.35, "20%", 145.08),
        (True, 20.0, 145.08),
        ("1'474.04", 13, 5),
    ],
)
def test_figures_that_add_up_or_cannot_be_judged_stay(before: object, rate: object, after: object):
    assert _contradiction(before, rate, after) is None
