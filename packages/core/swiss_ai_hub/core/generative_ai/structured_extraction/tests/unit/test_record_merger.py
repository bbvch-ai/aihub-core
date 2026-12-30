import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_merger import RecordMerger
from swiss_ai_hub.core.generative_ai.structured_extraction.text_window import TextWindow

pytestmark = pytest.mark.unit

Record = dict[str, RecordValue]


def _line(description: str, amount: float) -> Record:
    return {"description": description, "amount": amount}


def _paragraphs(records: list[Record]) -> str:
    """Records of two lines each, so none of them is a table row."""
    return "\n".join(f"Item: {record['description']}\nValue: {record['amount']} CHF" for record in records)


def _window(records: list[Record], repeated: list[Record] | None = None) -> TextWindow:
    return TextWindow(text=_paragraphs(records), repeated=_paragraphs(repeated or []))


def _table(records: list[Record]) -> TextWindow:
    return TextWindow(text="\n".join(f"| {record['description']} | {record['amount']} | CHF |" for record in records))


def test_single_window_keeps_identical_records() -> None:
    line = _line("Cable", 5.0)

    assert RecordMerger.merge([[line, dict(line)]], [_window([line, line])]) == [line, line]


def test_record_read_in_the_repeated_text_is_kept_once() -> None:
    laptop, dock, monitor = _line("Laptop", 1200.0), _line("Dock", 200.0), _line("Monitor", 300.0)

    merged = RecordMerger.merge(
        [[laptop, dock], [dict(dock), monitor]], [_window([laptop, dock]), _window([dock, monitor], repeated=[dock])]
    )

    assert merged == [laptop, dock, monitor]


def test_two_real_repeats_in_the_repeated_text_both_survive() -> None:
    line = _line("Cable", 5.0)

    merged = RecordMerger.merge(
        [[line, dict(line)], [dict(line), dict(line), dict(line)]],
        [_window([line, line]), _window([line, line, line], repeated=[line, line])],
    )

    assert len(merged) == 3


def test_equal_table_rows_of_adjacent_windows_are_all_kept() -> None:
    """A register of which only the supplier and the notice period are asked for has many equal rows."""
    rows = [_line("Hooli", 30), _line("Initech", 90)] * 20

    merged = RecordMerger.merge([rows, rows, rows], [_table(rows)] * 3)

    assert merged == rows * 3


def test_the_first_table_row_of_a_window_is_no_copy_of_the_last_one_before() -> None:
    line = _line("Hooli", 30)

    assert RecordMerger.merge([[line], [dict(line)]], [_table([line]), _table([line])]) == [line, line]


def test_line_items_that_take_the_invoice_number_from_the_opening_are_all_kept() -> None:
    rows = [_line("Cable", 5.0), _line("Cable", 5.0)]
    records = [{"invoice_number": "INV-7", **row} for row in rows]

    assert len(RecordMerger.merge([records, records], [_table(rows), _table(rows)])) == 4


def test_an_invoice_whose_lines_fill_several_windows_is_one_record() -> None:
    header = TextWindow(text="Invoice INV-7\nHooli AG\n| Dock | 200.00 |")
    lines = TextWindow(text="| Cable | 5.00 |\n| Monitor | 300.00 |")
    total = TextWindow(text="| Mouse | 20.00 |\n| Total | 525.00 |")
    start = {"invoice_number": "INV-7", "supplier": "Hooli AG", "total": None}
    end = {"invoice_number": "INV-7", "supplier": "Hooli AG", "total": 525.0}

    merged = RecordMerger.merge([[start], [dict(start)], [end]], [header, lines, total])

    assert merged == [end]


def test_an_invoice_is_continued_across_a_window_without_records() -> None:
    invoice = {"invoice_number": "INV-7", "supplier": "Hooli AG"}
    texts = [TextWindow(text="Invoice INV-7\nHooli AG"), TextWindow(text="Terms"), TextWindow(text="Page 9\nHooli AG")]

    assert RecordMerger.merge([[invoice], [], [dict(invoice)]], texts) == [invoice]


def test_the_first_invoice_of_a_bundle_read_again_from_the_opening_is_kept_once() -> None:
    first, second = {"invoice_number": "INV-1", "supplier": "Hooli AG"}, {"invoice_number": "INV-2", "supplier": "Acme"}
    texts = [TextWindow(text="Invoice INV-1\nHooli AG\nInvoice INV-2\nAcme"), TextWindow(text="Page 3\nThank you")]

    assert RecordMerger.merge([[first, second], [dict(first)]], texts) == [first, second]


def test_an_invoice_worded_differently_in_the_next_window_is_one_record() -> None:
    first = {"invoice_number": "INV-7", "recipient": "Acme AG\nPeter Muster\n6301 Zug"}
    second = {"invoice_number": "INV-7", "recipient": "ACME AG, 6301 Zug "}
    texts = [TextWindow(text="Invoice INV-7\nAcme AG\nPeter Muster\n6301 Zug"), TextWindow(text="Acme AG, 6301 Zug")]

    assert RecordMerger.merge([[first], [second]], texts) == [first]


def test_records_with_conflicting_values_are_both_kept() -> None:
    first, second = _line("Dock", 200.0), _line("Dock", 210.0)

    assert RecordMerger.merge([[first], [second]], [_window([first]), _window([second])]) == [first, second]


@pytest.mark.parametrize(("first", "second"), [("CHF 10", "CHF 10.50"), ("1'200", "1'200.75"), ("INV-7", "INV-7-2")])
def test_an_amount_or_number_written_as_text_must_be_equal(first: str, second: str) -> None:
    texts = [TextWindow(text=f"Dock\n{first}"), TextWindow(text=f"Dock\n{second}")]

    merged = RecordMerger.merge([[{"item": "Dock", "value": first}], [{"item": "Dock", "value": second}]], texts)

    assert len(merged) == 2


def test_equal_lines_after_the_repeated_text_are_kept_though_it_states_each_of_their_values() -> None:
    """Rows of a text that is no table as a whole, such as a short list under a long letter."""
    before, new = _line("Hooli", 30), _line("Initech", 30)
    repeated = "Hooli, 30\nInitech, 90"
    texts = [
        TextWindow(text=f"Initech, 30\n{repeated}"),
        TextWindow(text=f"{repeated}\nInitech, 30", repeated=repeated),
    ]
    last = _line("Initech", 90)

    merged = RecordMerger.merge([[new, before, last], [before, last, dict(new)]], texts)

    assert merged == [new, before, last, new]


def test_a_copy_missing_the_header_fields_fills_the_gaps() -> None:
    with_header = {"invoice_number": "INV-7", "description": "Dock", "amount": None}
    without_header = {"invoice_number": None, "description": "Dock", "amount": 200.0}
    texts = [TextWindow(text="Invoice INV-7\nDock"), TextWindow(text="Dock\n200.00", repeated="Dock")]

    merged = RecordMerger.merge([[with_header], [without_header]], texts)

    assert merged == [{"invoice_number": "INV-7", "description": "Dock", "amount": 200.0}]


def test_records_sharing_no_known_value_are_not_merged() -> None:
    texts = [TextWindow(text="x"), TextWindow(text="y")]

    assert len(RecordMerger.merge([[{"a": "x", "b": None}], [{"a": None, "b": "y"}]], texts)) == 2


def test_merge_does_not_mutate_the_input() -> None:
    first = [{"description": "Dock", "amount": None}]
    texts = [TextWindow(text="Dock"), TextWindow(text="Dock\n200.00", repeated="Dock")]

    RecordMerger.merge([first, [_line("Dock", 200.0)]], texts)

    assert first == [{"description": "Dock", "amount": None}]
