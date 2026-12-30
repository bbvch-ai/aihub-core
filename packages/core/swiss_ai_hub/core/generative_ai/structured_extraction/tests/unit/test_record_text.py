import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_text import RecordText

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("| Dock | 1'040.50 |", 1040.5),
        ("| Dock | 1,040.50 |", 1040.5),
        ("| Dock | 1.040,50 |", 1040.5),
        ("| Dock | -12 |", -12),
        ("| 30.11.2026 |", "2026-11-30"),
        ("| HOOLI  AG |", "Hooli AG"),
    ],
)
def test_a_value_is_found_however_the_document_writes_it(written: str, value: RecordValue) -> None:
    assert RecordText(written).has_row_with([value])


def test_a_value_is_counted_by_the_lines_stating_its_rarest_word() -> None:
    text = RecordText("Hooli AG\nHooli GmbH\nAcme AG")

    assert (text.times("Hooli AG"), text.times("Acme AG"), text.times("Initech")) == (2, 1, 0)


@pytest.mark.parametrize("value", [None, True, ""])
def test_a_value_without_words_is_never_found(value: RecordValue) -> None:
    text = RecordText("| True | |")

    assert text.times(value) == 0
    assert not text.has_row_with([value])


def test_values_on_different_rows_are_not_one_row() -> None:
    assert not RecordText("| Dock | 200 |\n| Cable | 5 |").has_row_with(["Dock", 5])
