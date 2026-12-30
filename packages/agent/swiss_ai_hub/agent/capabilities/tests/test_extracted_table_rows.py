import asyncio
import re
from contextlib import ExitStack
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from llama_index.core.utils import get_tokenizer
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import ExtractionFileStore
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import ExtractedTableTools
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.table_page import TablePage
from swiss_ai_hub.agent.capabilities.record_extraction.table_reading_budget import (
    FALLBACK_PAGE_TOKENS,
    PAGE_SHARE_OF_RESULT,
    TableReadingBudget,
)
from swiss_ai_hub.agent.capabilities.tests.test_extracted_table_tools import COLUMNS, ROWS, TOPIC, _entry
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import (
    LoopTableConfig,
    T,
    _config,
    _Thread,
)
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig

TOOLS = "swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools"
BUDGET = "swiss_ai_hub.agent.capabilities.record_extraction.table_reading_budget.TableReadingBudget"
CONTRACTS = ["Supplier", "Notice period"]
CONTRACT_ROWS = [[f"Supplier {number:03}", f"{number % 6 + 1} months"] for number in range(1, 251)]


def _patched(
    thread: _Thread,
    stored: Any,
    owned: bool | None,
    page: int | None,
    turn: int | None,
    counter: Any,
) -> ExitStack:
    stack = ExitStack()
    stack.enter_context(patch(f"{BUDGET}.counter", return_value=counter))
    if page:
        stack.enter_context(patch(f"{BUDGET}.page_tokens", return_value=page))
    if turn:
        stack.enter_context(patch(f"{BUDGET}.turn_tokens", return_value=turn))
    stack.enter_context(patch(f"{TOOLS}.ThreadContext.for_topic", return_value=thread))
    stack.enter_context(patch(f"{TOOLS}.ExtractionFileStore.read_table", AsyncMock(return_value=stored)))
    stack.enter_context(patch(f"{TOOLS}.ExtractionFileStore.owned_by", AsyncMock(return_value=owned)))
    return stack


async def _call(run_context: _Thread | None, user: UserIdentity | None, **arguments: Any) -> str:
    context = ToolContext(
        agent_config=_config(),
        displayer=MagicMock(spec=EventDisplayer),
        t=T,
        topic=TOPIC,
        run_context=run_context or _Thread(),
        user=user,
    )
    context.run_context.redis = MagicMock()
    return await ExtractedTableTools(context).read_extracted_table_rows(**arguments)


async def _read(
    thread: _Thread,
    stored: Any,
    run_context: _Thread | None = None,
    page: int | None = None,
    turn: int | None = None,
    user: UserIdentity | None = None,
    owned: bool | None = True,
    counter: Any = list,
    **arguments: Any,
) -> str:
    """Budgets are in tokens; the counter takes one token per character unless a test gives the real tokenizer."""
    with _patched(thread, stored, owned, page, turn, counter):
        return await _call(run_context, user, **arguments)


async def _read_side_by_side(
    thread: _Thread,
    stored: Any,
    run_context: _Thread,
    first_rows: tuple[int, ...],
    page: int,
    turn: int,
) -> list[str]:
    """The patches are on shared class attributes, so they are applied once around the round: patches started and
    stopped by calls that overlap restore each other's saved values in the wrong order and leave a call on the real
    budget, or a mock behind for the tests that follow."""
    with _patched(thread, stored, True, page, turn, list):
        return await asyncio.gather(*(_call(run_context, user=None, first_row=first) for first in first_rows))


async def _kept(*entries: Any) -> _Thread:
    thread = _Thread()
    for entry in entries:
        await ExtractedTables.add(thread, "tables", entry)
    return thread


def _row_numbers(result: str) -> list[int]:
    return [int(found.group(1)) for line in result.splitlines() if (found := re.match(r"(\d+),", line))]


@pytest.mark.asyncio
async def test_a_small_table_is_read_whole_with_its_row_numbers_and_said_to_be_complete():
    result = await _read(await _kept(_entry()), (COLUMNS, ROWS))

    assert "Table x1.csv (id x1): rows 1 to 3 of 3." in result
    assert "row,Path,File,Item,Quantity,Match" in result
    assert "3,orders/b.xlsx,b.xlsx,Tonique,9,yes" in result
    assert "These are the last rows: every row is read." in result


@pytest.mark.asyncio
async def test_a_long_table_is_read_page_by_page_until_every_row_is_covered():
    thread = await _kept(_entry())
    run = _Thread()
    read: list[int] = []
    first_row = 1
    while True:
        result = await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=2_000, first_row=first_row)
        read += _row_numbers(result)
        if "every row is read" in result:
            break
        assert f"call again with first_row {read[-1] + 1}" in result
        first_row = read[-1] + 1

    assert read == list(range(1, 251))


@pytest.mark.asyncio
async def test_only_the_columns_asked_for_are_read():
    result = await _read(await _kept(_entry()), (COLUMNS, ROWS), columns=["item", "Quantity"])

    assert "row,Item,Quantity\n1,Toner 125 ml,15\n" in result
    assert "a.xlsx" not in result


@pytest.mark.asyncio
async def test_rows_meeting_conditions_keep_their_numbers_in_the_table():
    where = [{"column": "Item", "operator": "contains", "value": "toner"}]

    result = await _read(await _kept(_entry()), (COLUMNS, ROWS), where=where, columns=["Item"])

    assert "matching rows 1 to 2 of 2 rows meeting the conditions, of 3 in the table (rows 1 to 2 in" in result
    assert _row_numbers(result) == [1, 2]


@pytest.mark.asyncio
async def test_following_the_hints_under_conditions_covers_every_matching_row_once():
    thread = await _kept(_entry())
    where = [{"column": "Notice period", "operator": "equals", "value": "3 months"}]
    expected = [number for number in range(1, 251) if number % 6 == 2]
    pages = [await _read(thread, (CONTRACTS, CONTRACT_ROWS), where=where, page=200, turn=100_000)]
    while found := re.search(r"call again with first_row (\d+)", pages[-1]):
        following = int(found.group(1))
        pages.append(
            await _read(thread, (CONTRACTS, CONTRACT_ROWS), where=where, page=200, turn=100_000, first_row=following)
        )

    read = [number for page in pages for number in _row_numbers(page)]

    assert read == expected
    assert len(pages) > 1
    assert f"matching rows 1 to {len(_row_numbers(pages[0]))} of {len(expected)} rows meeting" in pages[0]
    assert "(rows 2 to " in pages[0]
    assert "first_row counts the rows meeting the conditions, not the row column" in pages[0]
    assert "These are the last rows: every row is read." in pages[-1]


@pytest.mark.asyncio
async def test_an_answer_that_read_its_share_names_the_rows_it_left():
    thread = await _kept(_entry())
    run = _Thread()

    first = await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=2_000, turn=3_000)
    covered = _row_numbers(first)[-1]
    second = await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=2_000, turn=3_000, first_row=covered + 1)
    after_second = _row_numbers(second)[-1]
    third = await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=2_000, turn=3_000, first_row=after_second + 1)

    assert after_second > covered
    assert third.startswith("This answer cannot read more rows.")
    assert re.search(rf"Rows {after_second + 1} to \d+ are not read", third)
    assert f"Rows {after_second + 1} to 250 are not read" not in third
    assert "answer only for the pages you received" in third
    assert "offer to go on from first_row " + str(after_second + 1) in third


@pytest.mark.asyncio
async def test_a_budget_spent_on_another_table_names_no_count_of_rows_read():
    thread = await _kept(_entry("x1"), _entry("x2"))
    run = _Thread()

    await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=2_000, turn=2_000, table="x1")
    other = await _read(thread, (COLUMNS, ROWS), run, page=2_000, turn=2_000, table="x2")

    assert other.startswith("This answer cannot read more rows. Rows 1 to 3 are not read")
    assert "0 rows" not in other


@pytest.mark.asyncio
async def test_a_row_longer_than_a_page_is_cut_but_the_reading_moves_on():
    long_rows = [["Hooli", "liability " * 500], ["Initech", "none"]]

    result = await _read(await _kept(_entry()), (["Supplier", "Clause"], long_rows), page=300)

    assert _row_numbers(result) == [1]
    assert "…" in result
    assert "Row 1 is longer than a page" in result
    assert "call again with first_row 2" in result


@pytest.mark.asyncio
async def test_the_notes_the_figures_pass_on_are_passed_on_when_reading():
    result = await _read(await _kept(_entry(sample=True)), (COLUMNS, ROWS))

    assert "only a sample of the selection" in result
    assert "1 of the counted rows are marked unsure" in result
    assert "1 of the counted rows come from documents read only in part" in result


@pytest.mark.asyncio
async def test_rows_read_after_a_table_was_found_expired_tell_the_user_so():
    thread, run_context = await _kept(_entry()), _Thread()

    with pytest.raises(LookupError, match="expired"):
        await _read(thread, None, run_context)

    assert "the earlier table x1.csv (1 rows) is gone" in await _read(thread, (COLUMNS, ROWS), run_context)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("asked", "said"),
    [
        ({"where": [{"column": COLUMNS[0], "operator": "equals", "value": "nobody"}]}, "No row of table"),
        ({"first_row": 99}, "is past its end"),
        ({"turn": 1}, "cannot read more rows"),
    ],
)
async def test_a_reading_that_gives_no_rows_still_tells_the_user_a_table_is_gone(asked: dict[str, Any], said: str):
    thread, run_context = await _kept(_entry()), _Thread()
    with pytest.raises(LookupError, match="expired"):
        await _read(thread, None, run_context)

    result = await _read(thread, (COLUMNS, ROWS), run_context, **asked)

    assert said in result
    assert "is gone" in result


@pytest.mark.asyncio
async def test_a_table_whose_owner_is_no_longer_stored_counts_as_expired():
    thread, run_context = await _kept(_entry()), _Thread()

    with pytest.raises(LookupError, match="expired"):
        await _read(thread, (COLUMNS, ROWS), run_context, user=fake_user(), owned=None)

    assert "x1.csv" in await LostTables.note(run_context)


@pytest.mark.asyncio
async def test_a_row_past_the_end_or_before_the_first_is_named():
    thread = await _kept(_entry())

    assert "row 4 is past its end" in await _read(thread, (COLUMNS, ROWS), first_row=4)
    with pytest.raises(ValueError, match="from 1"):
        await _read(thread, (COLUMNS, ROWS), first_row=0)


@pytest.mark.asyncio
async def test_no_row_meeting_the_conditions_is_said_so():
    where = [{"column": "Item", "operator": "equals", "value": "Shampoo"}]

    assert "No row of table x1.csv" in await _read(await _kept(_entry()), (COLUMNS, ROWS), where=where)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("day", "said"), [("2026-01-01", "matching rows 1 to 1 of 1 rows"), ("2030-01-01", "No row of table x1.csv")]
)
async def test_rows_without_a_date_to_compare_are_named_whether_or_not_others_meet_the_conditions(day: str, said: str):
    rows = [["Alpina", "31.12.2025"], ["Jura", "2026-12-31"], ["Säntis", "open"]]
    where = [{"column": "End", "operator": "above", "value": day}]

    result = await _read(await _kept(_entry()), (["Supplier", "End"], rows), where=where)

    assert said in result
    assert "1 row meeting the other conditions is left out: End holds nothing" in result


@pytest.mark.asyncio
async def test_pages_read_side_by_side_share_one_answers_budget():
    run = _Thread()

    granted = await asyncio.gather(*(TableReadingBudget.grant(run, 400, 1_000) for _ in range(4)))

    assert sorted(granted) == [0, 200, 400, 400]


def test_a_page_stays_under_the_loops_cap_on_one_result():
    config = LoopTableConfig(**_config().model_dump(), tool_loop=ToolLoopConfig(max_result_tokens=2_000))

    assert TableReadingBudget.page_tokens(config) == int(2_000 * PAGE_SHARE_OF_RESULT)
    assert TableReadingBudget.page_tokens(_config()) == FALLBACK_PAGE_TOKENS


@pytest.mark.parametrize("columns", [3, 40, 120])
def test_a_cut_row_fits_the_page_however_many_columns_and_quote_marks_it_has(columns: int):
    header = [f"Column {index}" for index in range(columns)]
    cells = [f'He said "{index}", then, "again"' * 20 for index in range(columns)]
    characters = len(TablePage.of(header, [], 1, 10_000).text) + 4 * columns + 20

    page = TablePage.of(header, [(7, cells)], 1, characters)

    assert page.cut
    assert len(page.text) <= characters
    assert _row_numbers(page.text) == [7]


def test_a_page_ends_before_the_row_that_would_overflow_it():
    rows = [(number, [f"cell {number}"]) for number in range(1, 6)]

    page = TablePage.of(["A"], rows, 2, len("row,A\n") + 2 * len("2,cell 2\n"))

    assert (page.first, page.last, page.cut) == (2, 3, False)
    assert page.text == "row,A\n2,cell 2\n3,cell 3\n"


def _ahead(result: str) -> list[int]:
    found = re.search(r"call again with first_row (\d+), and in the same round with first_row ([\d, and]+):", result)
    if not found:
        return []
    return [int(found.group(1)), *(int(number) for number in re.findall(r"\d+", found.group(2)))]


@pytest.mark.asyncio
async def test_a_page_names_the_following_pages_so_they_are_read_side_by_side_and_cover_every_row():
    thread = await _kept(_entry())
    run = _Thread()
    first = await _read(thread, (CONTRACTS, CONTRACT_ROWS), run, page=600, turn=100_000)
    starts = _ahead(first)
    pages = await _read_side_by_side(thread, (CONTRACTS, CONTRACT_ROWS), run, tuple(starts), page=600, turn=100_000)

    read = _row_numbers(first) + [number for page in pages for number in _row_numbers(page)]

    assert len(starts) == 5
    assert starts[0] == _row_numbers(first)[-1] + 1
    assert read == list(range(1, read[-1] + 1))
    assert "read them side by side, one call each" in first


@pytest.mark.asyncio
async def test_only_pages_that_fit_what_the_answer_has_left_are_named():
    thread = await _kept(_entry())

    result = await _read(thread, (CONTRACTS, CONTRACT_ROWS), page=600, turn=1_500)

    assert _ahead(result) == []
    assert re.search(r"call again with first_row \d+\.", result)


def test_page_starts_match_the_pages_a_call_reads():
    rows = list(enumerate(CONTRACT_ROWS, start=1))
    starts = TablePage.starts(CONTRACTS, rows, 1, 500, 100_000, 4, list)
    pages = [TablePage.fitted(CONTRACTS, rows, start, 500, list) for start in starts]

    assert [page.first for page in pages] == starts
    assert all(page.last + 1 == following for page, following in zip(pages, starts[1:], strict=False))


AMOUNTS = ["Invoice", "Date", "Net", "VAT", "Gross", "Currency"]
AMOUNT_ROWS = [
    [
        f"INV-{n:05}",
        f"2025-{n % 12 + 1:02}-{n % 28 + 1:02}",
        f"{n * 7.13:.2f}",
        f"{n * 0.58:.2f}",
        f"{n * 7.71:.2f}",
        "CHF",
    ]
    for n in range(1, 2_001)
]


@pytest.mark.asyncio
async def test_a_page_of_short_numbers_fits_the_cap_in_real_tokens_and_says_where_to_go_on_first():
    tokenizer = get_tokenizer()

    result = await _read(await _kept(_entry()), (AMOUNTS, AMOUNT_ROWS), page=4_000, counter=tokenizer)

    page = result[result.index("row,Invoice") :]
    assert len(tokenizer(page)) <= 4_000
    assert len(page) < 4_000 * 4
    assert result.index("call again with first_row") < result.index("row,Invoice")


def test_a_fitted_page_is_counted_and_never_goes_past_its_tokens():
    rows = list(enumerate(AMOUNT_ROWS, start=1))
    tokenizer = get_tokenizer()

    page = TablePage.fitted(AMOUNTS, rows, 1, 3_000, tokenizer)

    assert page.tokens == len(tokenizer(page.text)) <= 3_000
    assert page.last > 50


@pytest.mark.asyncio
async def test_a_page_refused_in_a_round_names_only_its_own_rows_not_every_row_after_it():
    thread = await _kept(_entry())
    run = _Thread()
    one_page = len(TablePage.fitted(CONTRACTS, list(enumerate(CONTRACT_ROWS, start=1)), 1, 600, list).text)

    first, second, third = await _read_side_by_side(
        thread, (CONTRACTS, CONTRACT_ROWS), run, (1, 21, 41), page=600, turn=2 * one_page
    )

    assert not isinstance(TableReadingBudget.__dict__["turn_tokens"], Mock)
    assert not isinstance(ExtractionFileStore.__dict__["read_table"], Mock)
    refused = next(result for result in (first, second, third) if result.startswith("This answer cannot read"))
    found = re.search(r"Rows (\d+) to (\d+) are not read", refused)
    assert found is not None
    assert int(found.group(2)) < 250


@pytest.mark.asyncio
async def test_the_rows_of_a_table_extracted_for_another_person_in_the_conversation_are_not_read():
    thread = await _kept(_entry())

    with pytest.raises(PermissionError, match="extracted for another person"):
        await _read(thread, (COLUMNS, ROWS), user=fake_user(), owned=False)
    assert "rows 1 to 3 of 3" in await _read(thread, (COLUMNS, ROWS), user=fake_user(), owned=True)
