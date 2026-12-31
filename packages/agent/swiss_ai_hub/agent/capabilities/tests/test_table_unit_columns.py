import pytest

from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import TableUnitColumns


def _column(values: list[str]) -> list[list[str]]:
    return [[value] for value in values]


@pytest.mark.parametrize(
    "name",
    [
        "Currency",
        "Invoice currency",
        "Währung",
        "Rechnungswährung",
        "Währungscode",
        "Devise",
        "Valuta",
        "Unit",
        "Einheit",
    ],
)
def test_a_column_named_for_a_currency_or_unit_holds_units_whatever_it_writes(name: str):
    assert TableUnitColumns.of([name], _column(["Fr", "Gebinde"])) == [0]


@pytest.mark.parametrize(
    "values",
    [
        ["CHF", "EUR", "chf"],
        ["€", "$", "EUR"],
        ["€", "$"],
        ["£", "€"],
        ["kg", "t", "Stk"],
        ["pcs", "boxes", "m²"],
        ["m2", "m3", "kg"],
    ],
)
def test_a_column_of_currency_codes_signs_or_units_holds_units_whatever_its_name(values: list[str]):
    assert TableUnitColumns.of(["Code"], _column(values)) == [0]


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("Business unit", ["Sales", "IT"]),
        ("Category", ["Catering", "Cleaning", "IT"]),
        ("Currency", ["12.5", "8"]),
        ("Currency", ["12.5", "8", "n/a"]),
        ("Supplier", ["Alpenlink AG", "Edelweiss Catering GmbH"]),
        ("Status", ["open", "paid"]),
    ],
)
def test_names_words_numbers_and_long_text_are_no_units(name: str, values: list[str]):
    assert TableUnitColumns.of([name], _column(values)) == []


@pytest.mark.parametrize(
    "values",
    [
        ["S", "M", "L", "XL"],
        ["M", "L"],
        ["try", "pen", "mad"],
        ["FR", "FR"],
        ["HR", "H"],
        ["Fr.", "Hr."],
        ["St", "Fr"],
    ],
)
def test_sizes_and_words_that_only_look_like_units_or_codes_are_no_unit_column(values: list[str]):
    assert TableUnitColumns.of(["Code"], _column(values)) == []


def test_square_and_cubic_metres_are_units_in_a_unit_column():
    assert TableUnitColumns.mixed(["Quantity", "Einheit"], [["4", "m2"], ["2", "m3"]]) == [1]


@pytest.mark.parametrize(
    ("columns", "amount", "expected"),
    [
        (["Net amount", "VAT", "Net amount currency", "VAT currency"], 0, [2]),
        (["Net amount", "VAT", "Net amount currency", "VAT currency"], 1, [3]),
        (["Amount", "Currency", "Quantity", "Unit"], 0, [1]),
        (["Amount", "Currency", "Quantity", "Unit"], 2, [3]),
        (["Amount", "Vendor", "Currency"], 0, [2]),
        (["Amount", "Vendor", "Currency", "Unit"], 0, [2, 3]),
        (["Total quantity", "Total quantity unit", "Total", "Currency"], 0, [1]),
        (["Total quantity", "Total quantity unit", "Total", "Currency"], 2, [3]),
        (["total", "total_currency_code", "Currency"], 0, [1]),
        (["Menge", "Preis", "Unit", "Currency"], 0, [2]),
        (["Menge", "Preis", "Unit", "Currency"], 1, [2, 3]),
        (["Preis", "Unit", "Amount", "Currency"], 0, [1, 3]),
        (["Preis pro Menge", "Unit", "Amount", "Currency"], 0, [1, 3]),
        (["Liefermenge", "Currency", "Preis", "Unit"], 0, [3]),
        (["Anzahl", "Amount", "Currency"], 0, []),
    ],
)
def test_an_amount_is_given_per_its_own_unit_column_and_per_all_when_none_is_its_own(
    columns: list[str], amount: int, expected: list[int]
):
    units = [index for index, name in enumerate(columns) if "currency" in name.casefold() or name.endswith("nit")]

    currencies = [index for index in units if "currency" in columns[index].casefold()]

    assert TableUnitColumns.of_amount(columns, units, currencies, amount) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Betrag CHF", []),
        ("Betrag chf", []),
        ("Total (EUR)", []),
        ("Betrag in Franken", []),
        ("Preis Fr.", []),
        ("Amount SEK", []),
        ("Amount ($)", []),
        ("Kurs EUR/CHF", [1]),
        ("Umsatz FR", [1]),
        ("Betrag try", [1]),
        ("Betrag", [1]),
    ],
)
def test_an_amount_whose_name_states_its_one_currency_is_not_split(name: str, expected: list[int]):
    assert TableUnitColumns.of_amount([name, "Währung"], [1], [1], 0) == expected


def test_a_currency_column_named_after_an_amount_wins_over_the_currency_in_its_name():
    assert TableUnitColumns.of_amount(["Total EUR", "Vendor", "Total EUR currency"], [2], [2], 0) == [2]


@pytest.mark.parametrize("odd", ["CHF 5.00", "siehe Beilage zur Rechnung Nr."])
@pytest.mark.parametrize("name", ["Währung", "Code"])
def test_one_odd_cell_does_not_turn_a_currency_column_off(name: str, odd: str):
    assert TableUnitColumns.mixed([name], _column(["CHF"] * 192 + ["EUR"] * 47 + [odd])) == [0]


def test_currency_columns_are_told_from_unit_columns_by_name_or_values():
    columns = ["Einheit", "Währung", "Code", "Unit"]
    rows = [["kg", "CHF", "€", "CHF"], ["t", "CHF", "$", "EUR"]]

    assert TableUnitColumns.currencies(columns, rows, [0, 1, 2, 3]) == [1, 2, 3]


@pytest.mark.parametrize(
    ("cell", "label"),
    [
        ("Fr.", "CHF"),
        ("Stk.", "Stk."),
        ("m2", "m2"),
        (" ", "(empty)"),
        ("CHF 5.00", "(CHF 5.00)"),
        ("siehe Beilage zur Rechnung Nr.", "(siehe Beilage zur Rechn…)"),
    ],
)
def test_a_cell_holding_no_unit_names_its_group_in_brackets(cell: str, label: str):
    assert TableUnitColumns.label(cell) == label


def test_only_a_unit_column_with_two_units_in_the_rows_is_mixed():
    columns = ["Supplier", "Amount", "Currency"]
    mixed = [["A", "10", "CHF"], ["B", "20", "eur"], ["C", "5", ""]]
    single = [["A", "10", "CHF"], ["B", "20", "chf"], ["C", "5", ""]]

    assert TableUnitColumns.mixed(columns, mixed) == [2]
    assert TableUnitColumns.mixed(columns, single) == []


@pytest.mark.parametrize(
    ("spellings", "canonical"),
    [
        (
            [
                "CHF",
                "chf",
                "Fr.",
                "Fr",
                "SFr.",
                "sFr",
                "Franken",
                "Schweizer Franken",
                "francs suisses",
                "franchi svizzeri",
            ],
            "chf",
        ),
        (["EUR", "€", "Euro", "euros"], "eur"),
        (["USD", "US$", "US dollars"], "usd"),
        (["$", "Dollar", "dollars"], "$"),
        (["Stk.", "Stk", "Stück", "St.", "pce", "pcs", "pz."], "stk"),
        (["h", "Std.", "Stunden", "heures", "ore"], "h"),
        (["Pauschal", "psch.", "forfait"], "pauschal"),
        (["m²", "m2", "qm"], "m2"),
    ],
)
def test_the_spellings_of_one_currency_or_unit_are_one(spellings: list[str], canonical: str):
    assert {TableUnitColumns.canonical(spelling) for spelling in spellings} == {canonical}


def test_text_that_is_no_currency_or_unit_keeps_its_own_name():
    assert TableUnitColumns.canonical("Lancôme  Toner") == "lancome toner"
    assert TableUnitColumns.canonical("Euro AG") == "euro ag"


def test_a_column_writing_currencies_out_in_full_is_a_currency_column():
    rows = [["Schweizer Franken"], ["Euro"], ["francs suisses"], ["franchi svizzeri"]]

    assert TableUnitColumns.mixed(["Währung"], rows) == [0]


@pytest.mark.parametrize("name", ["ME", "Einh.", "Mengeneinh."])
def test_swiss_abbreviated_unit_column_names_hold_units(name: str):
    assert TableUnitColumns.mixed([name], _column(["Stk", "Std.", "Pauschal"])) == [0]


def test_a_bare_dollar_sign_is_kept_apart_from_us_dollars():
    assert TableUnitColumns.mixed(["Currency"], _column(["USD", "$", "USD"])) == [0]
    assert TableUnitColumns.mixed(["Currency"], _column(["$", "$"])) == []


def test_chf_written_as_fr_and_franken_is_no_second_currency():
    assert TableUnitColumns.mixed(["Währung"], _column(["CHF", "Fr.", "SFr.", "Franken"])) == []


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("Dollar", "$"),
        ("dollars", "$"),
        ("$", "$"),
        ("Fr.", "CHF"),
        ("Franken", "CHF"),
        ("SFr.", "CHF"),
        ("€", "EUR"),
        ("Euro", "EUR"),
        ("Stk.", "Stk."),
        ("try", "try"),
    ],
)
def test_a_currency_is_shown_by_its_code_and_anything_else_as_written(written: str, shown: str):
    assert TableUnitColumns.shown(written) == shown
