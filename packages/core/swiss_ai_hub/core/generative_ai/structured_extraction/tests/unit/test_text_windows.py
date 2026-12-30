import pytest

from swiss_ai_hub.core.generative_ai.structured_extraction.text_window import TextWindow
from swiss_ai_hub.core.generative_ai.structured_extraction.text_windows import TextWindows

pytestmark = pytest.mark.unit


def _words(text: str) -> list[str]:
    return text.split()


def _document(lines: int) -> str:
    return "\n\n".join(f"Position {n}: hardware item costs {n * 100} CHF." for n in range(1, lines + 1))


def test_blank_text_has_no_windows() -> None:
    assert TextWindows.split("  \n ", 100, 10, _words) == []


def test_text_within_the_budget_is_one_unchanged_window() -> None:
    text = _document(3)

    assert TextWindows.split(text, 100, 10, _words) == [TextWindow(text=text)]


def test_long_text_is_split_into_windows_within_the_budget() -> None:
    windows = TextWindows.split(_document(200), 120, 20, _words)

    assert len(windows) > 1
    assert all(len(_words(window.text)) <= 120 for window in windows)


def test_every_line_including_the_last_lands_in_a_window() -> None:
    windows = TextWindows.split(_document(200), 120, 20, _words)
    joined = "\n".join(window.text for window in windows)

    assert all(f"Position {n}:" in joined for n in range(1, 201))
    assert "Position 200: hardware item costs 20000 CHF." in windows[-1].text


def test_a_window_repeats_the_end_of_the_one_before() -> None:
    windows = TextWindows.split(_document(200), 120, 20, _words)

    for previous, following in zip(windows, windows[1:], strict=False):
        assert following.repeated
        assert following.text.startswith(following.repeated)
        assert previous.text.endswith(following.repeated)


def test_the_end_of_a_paragraph_on_one_long_line_is_repeated_by_sentences() -> None:
    paragraphs = "\n".join(" ".join(f"Item {p}-{n} costs {n} CHF." for n in range(1, 21)) for p in range(1, 11))

    windows = TextWindows.split(paragraphs, 120, 20, _words)

    assert len(windows) > 1
    assert all(window.repeated.startswith("Item ") for window in windows[1:])
    assert all(len(_words(window.text)) <= 120 for window in windows)


def test_the_end_of_a_long_line_without_sentences_is_repeated_by_words() -> None:
    windows = TextWindows.split(" ".join(f"word{n}" for n in range(500)), 120, 20, _words)

    assert len(windows) > 1
    assert all(len(_words(window.repeated)) == 20 for window in windows[1:])


def test_a_table_row_too_long_to_repeat_is_not_repeated_in_pieces() -> None:
    row = f"| {'cell ' * 95}|"

    windows = TextWindows.split("\n".join([_document(20), row, _document(30)]), 120, 20, _words)

    after_row = [window for previous, window in zip(windows, windows[1:], strict=False) if previous.text.endswith("|")]
    assert after_row
    assert all(not window.repeated for window in after_row)


def test_joined_windows_hold_the_text_they_share_once() -> None:
    text = _document(200)
    first, *rest = TextWindows.split(text, 120, 20, _words)

    joined = TextWindow.joined(rest)

    assert len(rest) > 1
    assert joined.repeated == rest[0].repeated
    assert [line for line in joined.text.removeprefix(joined.repeated).splitlines() if line] == [
        line for line in text.splitlines() if line and line not in first.text.splitlines()
    ]


def _markdown_table(rows: int) -> str:
    """A table as MinerU renders one: single line breaks, and amounts whose decimal point reads as a sentence end."""
    header = "| Pos | Description | Amount | Currency |\n|---|---|---|---|"
    lines = [f"| {n} | External SSD 2 TB | {n * 3}.50 | CHF |" for n in range(1, rows + 1)]
    return "\n".join([header, *lines])


def test_markdown_table_rows_are_never_cut_at_a_window_edge() -> None:
    """A cut row reads as a different record, an amount of 1156 instead of 1156.50."""
    table = _markdown_table(200)

    windows = TextWindows.split(table, 120, 20, _words)

    assert len(windows) > 1
    assert all(line in table.splitlines() for window in windows for line in window.text.splitlines())


def _csv(rows: int) -> str:
    return "\n".join(["supplier,notice,amount", *(f'Hooli AG,3 months,"{n},000"' for n in range(1, rows + 1))])


@pytest.mark.parametrize("table", [_markdown_table(200), _csv(200)], ids=["markdown", "csv"])
def test_every_table_row_is_in_exactly_one_window(table: str) -> None:
    windows = TextWindows.split(table, 120, 20, _words)

    assert len(windows) > 1
    assert [line for window in windows for line in window.text.splitlines()] == table.splitlines()


def _items(count: int, rows_per_item: int) -> str:
    """Items whose position is on their first row and whose amount is on their last."""
    notes = "\n".join(["|  | a note | |"] * (rows_per_item - 2))
    return "\n".join(f"| {n} | Dock | |\n{notes}\n|  | | {n}.50 |" for n in range(1, count + 1))


def test_an_item_of_several_rows_is_whole_in_exactly_one_window() -> None:
    table = _items(60, rows_per_item=3)

    windows = TextWindows.split(table, 120, 20, _words)

    assert len(windows) > 1
    assert all(window.text.splitlines()[0].endswith("| Dock | |") for window in windows)
    assert all(len(_words(window.text)) <= 120 for window in windows)
    assert [line for window in windows for line in window.text.splitlines()] == table.splitlines()


def test_an_item_longer_than_the_overlap_repeats_its_last_rows() -> None:
    windows = TextWindows.split(_items(10, rows_per_item=30), 120, 20, _words)

    cut = [window for window in windows[1:] if not window.text.splitlines()[0].endswith("| Dock | |")]
    assert cut
    assert all(window.repeated for window in cut)


def test_text_after_a_table_repeats_the_end_of_the_window_before() -> None:
    """The line after the last row may belong to it, such as a total split off from its invoice."""
    text = f"{_markdown_table(30)}\n{_document(60)}"

    windows = TextWindows.split(text, 120, 20, _words)

    assert all(bool(window.repeated) != window.text.startswith("| ") for window in windows[1:])
