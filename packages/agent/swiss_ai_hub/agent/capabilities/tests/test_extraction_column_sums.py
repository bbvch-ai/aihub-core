from swiss_ai_hub.agent.capabilities.record_extraction.extraction_column_sums import ExtractionColumnSums


def test_only_columns_holding_numbers_alone_are_summed():
    rows = [["a.xlsx", "Toner 125 ml", 15, 8.1], ["a.xlsx", "Toner 400 ml", 18, 23.3]]

    sums = ExtractionColumnSums.of(["File", "Item", "Quantity", "Price"], rows)

    assert sums == [("Quantity", "33"), ("Price", "31.4")]


def test_empty_cells_are_skipped_and_a_column_with_text_is_not_summed():
    rows = [[12, "12 pcs"], [None, 3], ["", 4]]

    assert ExtractionColumnSums.of(["Quantity", "Mixed"], rows) == [("Quantity", "12")]


def test_a_column_of_yes_and_no_is_not_summed():
    assert ExtractionColumnSums.of(["Paid"], [[True], [False]]) == []


def test_float_noise_never_shows_in_a_sum():
    assert ExtractionColumnSums.of(["Amount"], [[0.1], [0.2]]) == [("Amount", "0.3")]


def test_a_table_without_rows_has_no_sums():
    assert ExtractionColumnSums.of(["Amount"], []) == []


def test_amounts_in_several_currencies_are_summed_per_currency():
    rows = [["Alpenlink AG", 100.0, "CHF"], ["Zephyr AG", 50.5, "EUR"], ["Nordlicht", 200.0, "chf"]]

    assert ExtractionColumnSums.of(["Vendor", "Amount", "Currency"], rows) == [("Amount", "300 CHF, 50.5 EUR")]
    assert ExtractionColumnSums.mixed_units(["Vendor", "Amount", "Currency"], rows) == ["Currency"]


def test_amounts_in_one_currency_keep_one_sum():
    rows = [["Alpenlink AG", 100.0, "CHF"], ["Zephyr AG", 50.5, None]]

    assert ExtractionColumnSums.of(["Vendor", "Amount", "Currency"], rows) == [("Amount", "150.5")]
    assert ExtractionColumnSums.mixed_units(["Vendor", "Amount", "Currency"], rows) == []


def test_each_amount_is_split_by_its_own_currency_and_a_blank_one_kept_apart():
    columns = ["Net", "Net currency", "VAT", "VAT currency"]
    rows = [[100, "CHF", 8, "CHF"], [50, "EUR", 10, "EUR"], [10, "CHF", 1, None]]

    assert ExtractionColumnSums.of(columns, rows) == [("Net", "110 CHF, 50 EUR"), ("VAT", "8 CHF, 10 EUR, 1 (empty)")]
    assert ExtractionColumnSums.mixed_units(columns, rows) == ["Net currency", "VAT currency"]


def test_an_amount_is_not_split_by_the_unit_of_a_quantity():
    columns = ["Amount", "Currency", "Quantity", "Unit"]
    rows = [[100, "CHF", 2, "kg"], [50, "CHF", 1, "t"]]

    assert ExtractionColumnSums.of(columns, rows) == [("Amount", "150"), ("Quantity", "2 kg, 1 t")]
    assert ExtractionColumnSums.mixed_units(columns, rows) == ["Unit"]
