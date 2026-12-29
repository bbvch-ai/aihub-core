import pytest
from swiss_ai_hub.core.generative_ai import NormalizedDate, PeriodTextParser

from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import MAX_GROUPS, TableAggregation
from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition
from swiss_ai_hub.agent.capabilities.record_extraction.table_measure import TableMeasure
from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

COLUMNS = ["File", "Item name", "Size", "Quantity"]
ROWS = [
    ["a.xlsx", "Lancôme Toner", "125 ml", "15"],
    ["a.xlsx", "LANCOME  toner", "400 ml", "18"],
    ["b.xlsx", "Lancome Tonique Confort", "400 ml", "9"],
    ["b.xlsx", "Clarins Lotion", "200 ml", "4"],
    ["c.xlsx", "Lancome Toner", "125 ml", "about 3"],
]
COUNT = TableMeasure(function="count")
QUANTITY = TableMeasure(function="sum", column="Quantity")


def _when(column: str, operator: str, value: str) -> TableCondition:
    return TableCondition.model_validate({"column": column, "operator": operator, "value": value})


def test_a_sum_covers_every_row_and_names_the_rows_without_a_number():
    report = TableAggregation.report(COLUMNS, ROWS, [COUNT, QUANTITY], [], [])

    assert report.splitlines() == [
        "5 rows in the table.",
        "| Rows | Sum of Quantity |",
        "| --- | --- |",
        "| 5 | 46 |",
        "1 of these rows have no number in Quantity and are left out of it.",
    ]


def test_conditions_ignore_case_accents_and_repeated_spaces():
    where = [_when("Item name", "contains", "lancome toner")]

    report = TableAggregation.report(COLUMNS, ROWS, [QUANTITY], [], where)

    assert report.splitlines()[0] == '5 rows in the table, 3 meet the conditions (Item name contains "lancome toner").'
    assert "| 33 |" in report


def test_a_pattern_keeps_alternatives_and_excludes_with_not_matches():
    where = [_when("Item name", "matches", "toner|tonique"), _when("Item name", "not_matches", r"tonique\s")]

    matching = TableAggregation.matching(COLUMNS, ROWS, where)

    assert [row[1] for row in matching] == ["Lancôme Toner", "LANCOME  toner", "Lancome Toner"]


def test_groups_are_sorted_by_the_first_figure_and_totalled():
    where = [_when("Item name", "contains", "lancome")]

    lines = TableAggregation.report(COLUMNS, ROWS, [QUANTITY, COUNT], ["size"], where).splitlines()

    assert lines[1:6] == [
        "| Size | Sum of Quantity | Rows |",
        "| --- | --- | --- |",
        "| 400 ml | 27 | 2 |",
        "| 125 ml | 15 | 2 |",
        "| All 4 rows | 42 | 4 |",
    ]


def test_groups_merge_spellings_and_keep_the_first_one():
    lines = TableAggregation.report(COLUMNS, ROWS[:2], [COUNT], ["Item name"], []).splitlines()

    assert lines[3] == "| Lancôme Toner | 2 |"


def test_more_groups_than_listed_still_count_in_the_total():
    rows = [[str(index), "1"] for index in range(MAX_GROUPS + 3)]

    lines = TableAggregation.report(["Id", "Amount"], rows, [COUNT], ["Id"], []).splitlines()

    assert len([line for line in lines if line.startswith("| ") and line[2].isdigit()]) == MAX_GROUPS
    assert f"| All {MAX_GROUPS + 3} rows | {MAX_GROUPS + 3} |" in lines
    assert lines[-1] == "3 more groups are not listed; the last line counts them too."


def test_number_conditions_compare_numbers_and_skip_text():
    where = [_when("Quantity", "at_least", "9"), _when("Quantity", "below", "18")]

    matching = TableAggregation.matching(COLUMNS, ROWS, where)

    assert [row[3] for row in matching] == ["15", "9"]


@pytest.mark.parametrize("value", ["many", "03/04/2025", "31.02.2025"])
def test_a_comparison_with_neither_a_number_nor_a_certain_date_is_refused(value: str):
    conditions = [_when("Quantity", "above", value)]

    with pytest.raises(ValueError, match="no number or date .* YYYY-MM-DD"):
        TableAggregation.matching(COLUMNS, ROWS, conditions)


DATED = [
    ["Invoice", "Date"],
    ["1", "2025-06-30"],
    ["2", "01.07.2025"],
    ["3", "30. September 2025"],
    ["4", "2025-10-01"],
]


@pytest.mark.parametrize(
    ("conditions", "invoices"),
    [
        ([("at_least", "2025-07-01"), ("at_most", "2025-09-30")], ["2", "3"]),
        ([("above", "2025-07-01"), ("below", "2025-10-01")], ["3"]),
        ([("at_least", "Q3 2025"), ("at_most", "Q3 2025")], ["2", "3"]),
        ([("above", "Q3 2025")], ["4"]),
        ([("below", "01.07.2025")], ["1"]),
    ],
)
def test_dates_compare_by_day_however_the_table_writes_them(conditions: list[tuple[str, str]], invoices: list[str]):
    columns, *rows = DATED

    matching = TableAggregation.matching(columns, rows, [_when("Date", *condition) for condition in conditions])

    assert [row[0] for row in matching] == invoices


@pytest.mark.parametrize(
    ("column", "met"),
    [
        (["2024", "2025", "2026"], ["2025", "2026"]),
        (["2024-12-31", "2025-01-01", "open"], ["2025-01-01"]),
        (["2024", "2025-03-01", "2025-08-01"], ["2025-03-01", "2025-08-01"]),
        (["150", "2024", "3000.5"], ["3000.5"]),
    ],
)
def test_a_bare_year_is_a_date_unless_the_column_holds_other_numbers(column: list[str], met: list[str]):
    matching = TableAggregation.matching(["Year"], [[cell] for cell in column], [_when("Year", "at_least", "2025")])

    assert [row[0] for row in matching] == met


@pytest.mark.parametrize(
    ("column", "bound", "met"),
    [
        (["1.9812", "2.1345"], "1.9512", ["1.9812", "2.1345"]),
        (["1.1950", "1.2010"], "1.1987", ["1.2010"]),
        (["12.2024", "01.2025", "02.2025"], "12.2024", ["01.2025", "02.2025"]),
        (["11.2024", "12.2025"], "03.2025", ["12.2025"]),
        (["1.2025", "Februar 2025"], "12.2024", ["1.2025", "Februar 2025"]),
        (["5.2024", "10.2026", "12.2024", "4.2025"], "3.2025", ["10.2026", "4.2025"]),
        (["5.2024", "10.2026", "4.1875"], "3.2025", ["5.2024", "10.2026", "4.1875"]),
    ],
)
def test_a_rate_with_four_decimals_is_no_month_unless_the_column_is_certain_to_hold_dates(
    column: list[str], bound: str, met: list[str]
):
    matching, undated = TableAggregation.filtered(
        ["Value"], [[cell] for cell in column], [_when("Value", "above", bound)]
    )

    assert [row[0] for _, row in matching] == met
    assert undated == []


def test_reading_dates_takes_no_time_from_the_patterns(monkeypatch: pytest.MonkeyPatch):
    seconds = 0.0

    def slow_parse(cell: str) -> NormalizedDate | None:
        nonlocal seconds
        seconds += 10
        return PeriodTextParser.parse(cell)

    module = "swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation"
    monkeypatch.setattr(f"{module}.time.monotonic", lambda: seconds)
    monkeypatch.setattr(f"{module}.TableDate.parse", slow_parse)
    where = [_when("Date", "at_least", "2025-07-01"), _when("Invoice", "matches", "^[23]")]
    columns, *rows = DATED

    assert [row[0] for row in TableAggregation.matching(columns, rows, where)] == ["2", "3"]


def test_rows_left_out_for_their_date_are_kept_apart_only_when_they_meet_the_other_conditions():
    rows = [
        ["Alpina", ""],
        ["Alpina", "03/04/2025"],
        ["Alpina", "2025-08-01"],
        ["Alpina", "2025-01-01"],
        ["Jura", "open"],
    ]
    where = [_when("Date", "at_least", "2025-07-01"), _when("Supplier", "equals", "alpina")]

    met, undated = TableAggregation.filtered(["Supplier", "Date"], rows, where)

    assert [number for number, _ in met] == [3]
    assert undated == [(1, ""), (1, "03/04/2025")]


@pytest.mark.parametrize(
    ("operator", "value", "met"), [("at_least", "1300", ["1500"]), ("at_most", "2025-12-31", ["1200", "1500"])]
)
def test_a_cell_with_a_year_that_does_not_exist_fails_no_comparison(operator: str, value: str, met: list[str]):
    rows = [["1200"], ["0000"], ["1500"]]

    matching = TableAggregation.matching(["Cost center"], rows, [_when("Cost center", operator, value)])

    assert [row[0] for row in matching] == met


def test_a_number_that_cannot_be_read_is_still_left_out_without_a_word():
    met, undated = TableAggregation.filtered(COLUMNS, ROWS, [_when("Quantity", "at_least", "15")])

    assert ([number for number, _ in met], undated) == ([1, 2], [])


def test_min_max_and_average():
    measures = [TableMeasure(function=name, column="Quantity") for name in ("min", "max", "average")]

    report = TableAggregation.report(COLUMNS, ROWS, measures, [], [])

    assert "| 4 | 18 | 11.5 |" in report


def test_no_matching_row_shows_how_the_column_is_spelled():
    report = TableAggregation.report(COLUMNS, ROWS, [COUNT], [], [_when("Item name", "equals", "Toner")])

    assert report.splitlines()[1].startswith("No row meets the conditions. Values in Item name: Lancôme Toner;")


def test_an_unknown_column_names_the_columns_there_are():
    with pytest.raises(LookupError, match="Its columns: File, Item name, Size, Quantity"):
        TableAggregation.report(COLUMNS, ROWS, [COUNT], ["Brand"], [])


@pytest.mark.parametrize(
    ("measures", "group_by"),
    [([], []), ([TableMeasure(function="sum")], []), ([COUNT], ["File", "Item name", "Size", "Quantity"])],
)
def test_requests_the_table_cannot_answer_are_refused(measures: list[TableMeasure], group_by: list[str]):
    with pytest.raises(ValueError):
        TableAggregation.report(COLUMNS, ROWS, measures, group_by, [])


@pytest.mark.parametrize(("cell", "number"), [("15", 15.0), (" -2.5 ", -2.5), ("1e-05", 0.00001), ("1'200", None)])
def test_a_cell_is_a_number_only_as_python_writes_one(cell: str, number: float | None):
    assert TableNumber.parse(cell) == number


def test_written_numbers_carry_no_float_noise():
    assert TableNumber.written(0.1 + 0.2) == "0.3"
    assert TableNumber.written(552.0) == "552"


def test_an_invalid_pattern_is_refused_before_any_row_is_read():
    condition = _when("Item name", "matches", "toner(")

    with pytest.raises(ValueError, match="no valid regular expression"):
        TableAggregation.matching(COLUMNS, ROWS, [condition])


def test_a_pattern_longer_than_the_limit_is_refused():
    condition = _when("Item name", "matches", "a" * 501)

    with pytest.raises(ValueError, match="longer than 500 characters"):
        TableAggregation.matching(COLUMNS, ROWS, [condition])


def test_a_pattern_that_backtracks_without_end_is_stopped(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation.PATTERN_SECONDS", 0.2)
    rows = [["a.xlsx", "a" * 40 + "!", "1 ml", "1"]]

    condition = _when("Item name", "matches", "(a|a)+b")

    with pytest.raises(ValueError, match="took longer than"):
        TableAggregation.matching(COLUMNS, rows, [condition])


def test_a_pattern_folds_sharp_s_like_the_other_text_conditions():
    rows = [["a.xlsx", "Straße 12", "1 ml", "1"], ["a.xlsx", "Strasse 14", "1 ml", "1"]]
    pattern, text = _when("Item name", "matches", "straße"), _when("Item name", "contains", "straße")

    assert TableAggregation.matching(COLUMNS, rows, [pattern]) == TableAggregation.matching(COLUMNS, rows, [text])
    assert len(TableAggregation.matching(COLUMNS, rows, [pattern])) == 2


def test_equals_compares_a_number_field_stored_as_a_float_by_value():
    rows = [
        ["a.xlsx", "Toner", "50 ml", "2.0"],
        ["a.xlsx", "Toner", "50 ml", "12.0"],
        ["a.xlsx", "Toner", "50 ml", "2"],
    ]

    assert len(TableAggregation.matching(COLUMNS, rows, [_when("Quantity", "equals", "2")])) == 2
    assert len(TableAggregation.matching(COLUMNS, rows, [_when("Quantity", "not_equals", "2")])) == 1


def test_equals_keeps_comparing_text_as_written():
    rows = [["a.xlsx", "Toner 2", "50 ml", "1"], ["a.xlsx", "Toner", "50 ml", "1"]]

    assert len(TableAggregation.matching(COLUMNS, rows, [_when("Item name", "equals", "toner")])) == 1


def test_no_matching_row_shows_the_spellings_of_the_first_text_condition():
    where = [_when("Quantity", "above", "0"), _when("Item name", "equals", "Toner")]

    report = TableAggregation.report(COLUMNS, ROWS, [COUNT], [], where)

    assert report.splitlines()[1].startswith("No row meets the conditions. Values in Item name: Lancôme Toner;")


def test_a_number_condition_alone_gets_no_spelling_hint():
    report = TableAggregation.report(COLUMNS, ROWS, [COUNT], [], [_when("Quantity", "above", "1000")])

    assert report.splitlines()[1:] == []


def test_a_spent_budget_stops_even_a_cheap_pattern_instead_of_running_without_limit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation.PATTERN_SECONDS", 0.0)
    condition = _when("Item name", "matches", "toner")

    with pytest.raises(ValueError, match="took longer than"):
        TableAggregation.matching(COLUMNS, ROWS, [condition])


def test_a_budget_spent_on_earlier_rows_stops_the_later_ones(monkeypatch: pytest.MonkeyPatch):
    clock = iter([0.0, 0.5, 3.0])
    monkeypatch.setattr(
        "swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation.time.monotonic", lambda: next(clock)
    )
    rows = [["a.xlsx", "Toner", "50 ml", "1"], ["a.xlsx", "Toner", "50 ml", "1"]]
    condition = _when("Item name", "matches", "toner")

    with pytest.raises(ValueError, match="took longer than"):
        TableAggregation.matching(COLUMNS, rows, [condition])


def test_each_count_names_its_conditions_with_long_values_cut():
    where = [_when("Item name", "matches", "toner|" + "x" * 300), _when("Item name", "not_contains", "tonique")]

    first_line = TableAggregation.report(COLUMNS, ROWS, [COUNT], [], where).splitlines()[0]

    assert first_line.startswith('5 rows in the table, 3 meet the conditions (Item name matches "toner|x')
    assert '…" and Item name not_contains "tonique").' in first_line
    assert len(first_line) < 300


def test_many_conditions_are_named_within_a_bound():
    where = [_when("Item name", "not_contains", f"brand {number}") for number in range(50)]

    first_line = TableAggregation.report(COLUMNS, ROWS, [COUNT], [], where).splitlines()[0]

    assert len(first_line) <= len("5 rows in the table, 5 meet the conditions ().") + 400
    assert first_line.endswith("…).")


INVOICE_COLUMNS = ["File", "Vendor", "Amount", "Currency"]
INVOICES = [
    ["1.pdf", "Alpenlink AG", "100", "CHF"],
    ["2.pdf", "Alpenlink AG", "50", "EUR"],
    ["3.pdf", "Zephyr AG", "200", "CHF"],
    ["4.pdf", "Nordlicht GmbH", "30", "eur"],
]
AMOUNT = TableMeasure(function="sum", column="Amount")


def test_a_total_over_amounts_in_several_currencies_is_given_per_currency():
    report = TableAggregation.report(INVOICE_COLUMNS, INVOICES, [AMOUNT], [], [])

    assert report.splitlines()[1:5] == [
        "| Currency | Sum of Amount |",
        "| --- | --- |",
        "| CHF | 300 |",
        "| EUR | 80 |",
    ]
    assert "380" not in report
    assert "one total per currency or unit" in report.splitlines()[-1]


def test_a_vendor_billing_in_two_currencies_and_the_last_lines_are_split_per_currency():
    report = TableAggregation.report(INVOICE_COLUMNS, INVOICES, [COUNT, AMOUNT], ["Vendor"], [])

    assert report.splitlines()[1:9] == [
        "| Vendor | Currency | Rows | Sum of Amount |",
        "| --- | --- | --- | --- |",
        "| Alpenlink AG | CHF | 1 | 100 |",
        "| Alpenlink AG | EUR | 1 | 50 |",
        "| Zephyr AG | CHF | 1 | 200 |",
        "| Nordlicht GmbH | eur | 1 | 30 |",
        "| All 2 CHF rows |  | 2 | 300 |",
        "| All 2 EUR rows |  | 2 | 80 |",
    ]


def test_an_amount_is_split_by_its_currency_and_never_by_the_unit_of_a_quantity_named_like_it():
    columns = ["Total quantity", "Total quantity unit", "Total", "Currency"]
    rows = [["1", "kg", "100", "CHF"], ["2", "t", "50", "EUR"], ["3", "kg", "7", "EUR"]]

    report = TableAggregation.report(columns, rows, [TableMeasure(function="sum", column="Total")], [], [])

    assert report.splitlines()[1:5] == [
        "| Currency | Sum of Total |",
        "| --- | --- |",
        "| CHF | 100 |",
        "| EUR | 57 |",
    ]


def test_grouped_by_currency_no_line_adds_the_currencies():
    report = TableAggregation.report(INVOICE_COLUMNS, INVOICES, [AMOUNT], ["Currency"], [])

    assert [line for line in report.splitlines() if line.startswith("| All")] == []
    assert "380" not in report


def test_a_count_alone_still_covers_every_row_in_one_figure():
    report = TableAggregation.report(INVOICE_COLUMNS, INVOICES, [COUNT], ["Vendor"], [])

    assert "| All 4 rows | 4 |" in report.splitlines()
    assert "several currencies" not in report


def test_rows_left_in_one_currency_keep_one_total_over_all_of_them():
    where = [_when("Currency", "equals", "chf")]

    report = TableAggregation.report(INVOICE_COLUMNS, INVOICES, [AMOUNT], ["Vendor"], where)

    assert "| All 2 rows | 300 |" in report.splitlines()
    assert "several currencies" not in report


def test_a_row_without_a_currency_is_its_own_group_once_the_currencies_are_mixed():
    rows = [*INVOICES, ["5.pdf", "Zephyr AG", "7", ""]]

    report = TableAggregation.report(INVOICE_COLUMNS, rows, [AMOUNT], ["Vendor"], [])

    assert "| All 1 (empty) rows |  | 7 |" in report.splitlines()
    assert "| All 2 CHF rows |  | 300 |" in report.splitlines()


def test_a_sum_of_amounts_is_not_split_by_the_unit_of_a_quantity():
    columns = ["Amount", "Currency", "Quantity", "Unit"]
    rows = [["100", "CHF", "2", "kg"], ["50", "CHF", "1", "t"], ["30", "EUR", "4", "kg"]]

    report = TableAggregation.report(columns, rows, [AMOUNT], [], [])

    assert report.splitlines()[1:5] == [
        "| Currency | Sum of Amount |",
        "| --- | --- |",
        "| CHF | 150 |",
        "| EUR | 30 |",
    ]
    assert "(Currency)" in report.splitlines()[-1]


def test_unlisted_groups_of_currencies_and_units_are_said_to_be_counted_in_no_line():
    currencies = ["CHF", "EUR", "USD", "GBP", "JPY", "SEK", "NOK", "DKK"]
    units = ["kg", "t", "pcs", "box", "l", "m", "set"]
    columns = ["Amount", "Note", "Currency", "Unit"]
    rows = [["10", "", currency, unit] for currency in currencies for unit in units]

    report = TableAggregation.report(columns, rows, [AMOUNT], [], [])

    assert "6 more groups are not listed; no line above counts them" in report
    assert "| All" not in report


NET_VAT_COLUMNS = ["Vendor", "Net", "Net currency", "VAT", "VAT currency", "Gross", "Gross currency"]
NET_VAT_ROWS = [
    ["Alpenlink AG", "100", "CHF", "8", "CHF", "108", "CHF"],
    ["Bavaria Druck GmbH", "50", "EUR", "10", "EUR", "60", "EUR"],
    ["Alpenlink AG", "20", "CHF", "2", "", "22", "CHF"],
]
NET_VAT_GROSS = [TableMeasure(function="sum", column=column) for column in ("Net", "VAT", "Gross")]


def test_amounts_with_a_currency_each_are_given_in_a_table_each_so_a_blank_vat_currency_never_splits_the_net():
    report = TableAggregation.report(NET_VAT_COLUMNS, NET_VAT_ROWS, [COUNT, *NET_VAT_GROSS], [], [])

    assert report.splitlines()[1:17] == [
        "| Net currency | Rows | Sum of Net |",
        "| --- | --- | --- |",
        "| CHF | 2 | 120 |",
        "| EUR | 1 | 50 |",
        "",
        "| VAT currency | Sum of VAT |",
        "| --- | --- |",
        "| EUR | 10 |",
        "| CHF | 8 |",
        "| (empty) | 2 |",
        "",
        "| Gross currency | Sum of Gross |",
        "| --- | --- |",
        "| CHF | 130 |",
        "| EUR | 60 |",
        "These rows hold amounts in several currencies or units (Net currency, VAT currency, Gross currency), so "
        "every figure is given per its own currency or unit column and none adds them together: answer with one "
        "total per currency or unit, never with one added up.",
    ]


def test_amounts_per_vendor_end_each_table_with_the_totals_in_its_own_currencies():
    report = TableAggregation.report(NET_VAT_COLUMNS, NET_VAT_ROWS, NET_VAT_GROSS[:2], ["Vendor"], [])

    totals = [line for line in report.splitlines() if line.startswith("| All")]

    assert totals == [
        "| All 2 CHF rows |  | 120 |",
        "| All 1 EUR rows |  | 50 |",
        "| All 1 CHF rows |  | 8 |",
        "| All 1 EUR rows |  | 10 |",
        "| All 1 (empty) rows |  | 2 |",
    ]


def test_a_condition_on_chf_meets_the_rows_written_fr_and_a_group_holds_every_spelling():
    columns = ["Nr", "Betrag", "Währung"]
    rows = [["1", "100", "CHF"], ["2", "50", "Fr."], ["3", "30", "EUR"], ["4", "20", "SFr."]]
    total = [TableMeasure(function="sum", column="Betrag")]

    filtered = TableAggregation.report(columns, rows, total, [], [_when("Währung", "equals", "CHF")])
    grouped = TableAggregation.report(columns, rows, total, ["Währung"], [])

    assert "| 170 |" in filtered.splitlines()
    assert grouped.splitlines()[3:5] == ["| CHF | 170 |", "| EUR | 30 |"]


def test_groups_of_one_currency_are_named_by_its_code_whatever_their_first_row_writes():
    columns = ["Lieferant", "Betrag", "Währung"]
    rows = [["Alpenlink AG", "50", "Fr."], ["Zephyr AG", "100", "Franken"], ["Bavaria GmbH", "30", "€"]]

    report = TableAggregation.report(columns, rows, [TableMeasure(function="sum", column="Betrag")], ["Lieferant"], [])

    assert report.splitlines()[3:8] == [
        "| Zephyr AG | CHF | 100 |",
        "| Alpenlink AG | CHF | 50 |",
        "| Bavaria GmbH | EUR | 30 |",
        "| All 2 CHF rows |  | 150 |",
        "| All 1 EUR rows |  | 30 |",
    ]


def _sum(column: str) -> list[TableMeasure]:
    return [TableMeasure(function="sum", column=column)]


@pytest.mark.parametrize(
    ("column", "values"), [("Kanton", ["FR", "ZH"]), ("Sprache", ["FR", "FR"]), ("Abteilung", ["HR", "H"])]
)
def test_text_that_only_looks_like_a_currency_or_unit_groups_as_written(column: str, values: list[str]):
    rows = [[value, "10"] for value in values]

    report = TableAggregation.report([column, "Betrag"], rows, _sum("Betrag"), [column], [])

    groups = [line.split(" | ")[0].removeprefix("| ") for line in report.splitlines()[3:-1]]
    assert groups == list(dict.fromkeys(values))
    assert report.splitlines()[-1] == "| All 2 rows | 20 |"


def test_equals_on_a_text_column_does_not_read_a_department_as_a_unit():
    columns, rows = ["Abteilung", "Betrag"], [["HR", "10"], ["H", "20"], ["IT", "5"]]

    assert TableAggregation.matching(columns, rows, [_when("Abteilung", "equals", "H")]) == [["H", "20"]]


def test_a_filter_leaving_one_canton_still_shows_it_as_the_table_does():
    columns, rows = ["Kanton", "Betrag"], [["FR", "10"], ["ZH", "20"]]

    report = TableAggregation.report(columns, rows, _sum("Betrag"), ["Kanton"], [_when("Kanton", "equals", "FR")])

    assert "| FR | 10 |" in report.splitlines()


@pytest.mark.parametrize(
    ("units", "lines"),
    [
        (["Stk", "Stk", "Stk"], ["| CHF | 107 |", "| EUR | 50 |"]),
        (["kg", "kg", "t"], ["| kg | CHF | 100 |", "| kg | EUR | 50 |", "| t | CHF | 7 |"]),
    ],
)
def test_a_price_before_its_unit_is_still_split_by_the_currency(units: list[str], lines: list[str]):
    amounts = [("100", "CHF"), ("50", "EUR"), ("7", "CHF")]
    rows = [["1", price, unit, currency] for (price, currency), unit in zip(amounts, units, strict=True)]

    report = TableAggregation.report(["Menge", "Preis", "Einheit", "Währung"], rows, _sum("Preis"), [], [])

    assert report.splitlines()[3:-1] == lines


def test_a_cell_that_is_no_currency_is_its_own_group_and_the_currencies_stay_apart():
    rows = [["100", "CHF"]] * 192 + [["100", "EUR"]] * 47 + [["100", "CHF 5.00"]]

    report = TableAggregation.report(["Betrag", "Währung"], rows, _sum("Betrag"), [], [])

    assert report.splitlines()[3:6] == ["| CHF | 19200 |", "| EUR | 4700 |", "| (CHF 5.00) | 100 |"]
    assert "24000" not in report


def test_an_amount_converted_to_one_currency_keeps_one_total():
    columns, rows = ["Betrag", "Währung", "Betrag CHF"], [["100", "CHF", "100"], ["50", "EUR", "47"]]

    report = TableAggregation.report(columns, rows, _sum("Betrag CHF"), [], [])

    assert report.splitlines()[-1] == "| 147 |"
