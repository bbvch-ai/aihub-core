import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import TableUnitColumns


def _column(values: list[str]) -> list[list[str]]:
    return [[value] for value in values]


@pytest.mark.parametrize("name", ["Currency", "Invoice currency", "Währung", "Devise", "Valuta", "Unit", "Einheit"])
def test_a_column_named_for_a_currency_or_unit_holds_units_whatever_it_writes(name: str):
    assert TableUnitColumns.of([name], _column(["Fr", "Gebinde"])) == [0]


@pytest.mark.parametrize(
    "values", [["CHF", "EUR", "chf"], ["€", "$", "EUR"], ["kg", "t", "Stk"], ["pcs", "boxes", "m²"]]
)
def test_a_column_of_currency_codes_signs_or_units_holds_units_whatever_its_name(values: list[str]):
    assert TableUnitColumns.of(["Code"], _column(values)) == [0]


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("Business unit", ["Sales", "IT"]),
        ("Category", ["Catering", "Cleaning", "IT"]),
        ("Currency", ["CHF 1200", "EUR"]),
        ("Currency", ["12.5", "8"]),
        ("Supplier", ["Alpenlink AG", "Edelweiss Catering GmbH"]),
        ("Status", ["open", "paid"]),
    ],
)
def test_names_words_numbers_and_long_text_are_no_units(name: str, values: list[str]):
    assert TableUnitColumns.of([name], _column(values)) == []


def test_a_column_of_mostly_other_words_is_no_unit_column():
    assert TableUnitColumns.of(["Size"], _column(["S", "M", "L", "XL"])) == []


def test_only_a_unit_column_with_two_units_in_the_rows_is_mixed():
    columns = ["Supplier", "Amount", "Currency"]
    mixed = [["A", "10", "CHF"], ["B", "20", "eur"], ["C", "5", ""]]
    single = [["A", "10", "CHF"], ["B", "20", "chf"], ["C", "5", ""]]

    assert TableUnitColumns.mixed(columns, mixed) == [2]
    assert TableUnitColumns.mixed(columns, single) == []
