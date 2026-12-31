import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.extraction_column_sums import ExtractionColumnSums


def test_only_columns_holding_numbers_alone_are_summed():
    rows = [["a.xlsx", "Toner 125 ml", 15, 8.1], ["a.xlsx", "Toner 400 ml", 18, 23.3]]

    sums, _ = ExtractionColumnSums.of(["File", "Item", "Quantity", "Price"], rows)

    assert sums == [("Quantity", "33"), ("Price", "31.4")]


def test_empty_cells_are_skipped_and_a_column_with_text_is_not_summed():
    rows = [[12, "12 pcs"], [None, 3], ["", 4]]

    assert ExtractionColumnSums.of(["Quantity", "Mixed"], rows)[0] == [("Quantity", "12")]


def test_a_column_of_yes_and_no_is_not_summed():
    assert ExtractionColumnSums.of(["Paid"], [[True], [False]])[0] == []


def test_float_noise_never_shows_in_a_sum():
    assert ExtractionColumnSums.of(["Amount"], [[0.1], [0.2]])[0] == [("Amount", "0.3")]


def test_a_table_without_rows_has_no_sums():
    assert ExtractionColumnSums.of(["Amount"], [])[0] == []


def test_amounts_in_several_currencies_are_summed_per_currency():
    rows = [["Alpenlink AG", 100.0, "CHF"], ["Zephyr AG", 50.5, "EUR"], ["Nordlicht", 200.0, "chf"]]

    assert ExtractionColumnSums.of(["Vendor", "Amount", "Currency"], rows) == (
        [("Amount", "300 CHF, 50.5 EUR")],
        ["Currency"],
    )


@pytest.mark.parametrize("name", ["Currency", "Paid in"])
def test_a_dollar_of_unknown_currency_is_never_added_to_us_dollars(name: str):
    rows = [["Five Guys", 23.19, "USD"], ["Five Guys", 23.76, "CAD"], ["Harbour Cafe", 14.5, "$"]]

    assert ExtractionColumnSums.of(["Vendor", "Amount", name], rows) == (
        [("Amount", "23.19 USD, 23.76 CAD, 14.5 $")],
        [name],
    )


def test_amounts_in_one_currency_keep_one_sum():
    rows = [["Alpenlink AG", 100.0, "CHF"], ["Zephyr AG", 50.5, None]]

    assert ExtractionColumnSums.of(["Vendor", "Amount", "Currency"], rows) == ([("Amount", "150.5")], [])


def test_each_amount_is_split_by_its_own_currency_and_a_blank_one_kept_apart():
    columns = ["Net", "Net currency", "VAT", "VAT currency"]
    rows = [[100, "CHF", 8, "CHF"], [50, "EUR", 10, "EUR"], [10, "CHF", 1, None]]

    assert ExtractionColumnSums.of(columns, rows) == (
        [("Net", "110 CHF, 50 EUR"), ("VAT", "8 CHF, 10 EUR, 1 (empty)")],
        ["Net currency", "VAT currency"],
    )


def test_an_amount_is_not_split_by_the_unit_of_a_quantity():
    columns = ["Amount", "Currency", "Quantity", "Unit"]
    rows = [[100, "CHF", 2, "kg"], [50, "CHF", 1, "t"]]

    assert ExtractionColumnSums.of(columns, rows) == ([("Amount", "150"), ("Quantity", "2 kg, 1 t")], ["Unit"])


def test_an_amount_is_split_by_its_currency_and_never_by_the_unit_of_a_quantity_named_like_it():
    columns = ["Total quantity", "Total quantity unit", "Total", "Currency"]
    rows = [[1, "kg", 100.0, "CHF"], [2, "t", 50.0, "EUR"], [3, "kg", 7.0, "EUR"]]

    assert ExtractionColumnSums.of(columns, rows) == (
        [("Total quantity", "4 kg, 2 t"), ("Total", "100 CHF, 57 EUR")],
        ["Total quantity unit", "Currency"],
    )


def test_chf_written_as_fr_or_franken_is_summed_as_one_currency_and_apart_from_eur():
    rows = [[100.0, "CHF"], [50.0, "Fr."], [25.0, "Franken"], [30.0, "EUR"], [20.0, "€"]]

    assert ExtractionColumnSums.of(["Betrag", "Währung"], rows) == ([("Betrag", "175 CHF, 50 EUR")], ["Währung"])


def test_quantities_in_swiss_abbreviated_units_are_summed_per_unit():
    rows = [[3, "Stk."], [2, "Std."], [4, "Stück"], [1, "Pauschal"]]

    assert ExtractionColumnSums.of(["Menge", "ME"], rows) == ([("Menge", "7 Stk., 2 Std., 1 Pauschal")], ["ME"])


def test_many_remarks_in_the_currency_column_are_counted_not_listed():
    rows = [[10, "CHF"]] * 60 + [[1, f"Beleg {number}"] for number in range(50)]

    sums, _ = ExtractionColumnSums.of(["Betrag", "Währung"], rows)

    assert sums[0][1].startswith("600 CHF, 1 (Beleg 0), ")
    assert sums[0][1].endswith(", 21 more not listed")
