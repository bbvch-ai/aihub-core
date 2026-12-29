"""Figures and rows over documents read only in part reach the user with a notice naming those documents, whatever the
model writes: told only in the tool's result, a model left it out of one answer in five."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import ExtractedTableTools
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.partly_read_documents import DOCUMENTS_NAMED
from swiss_ai_hub.agent.capabilities.tests.test_extracted_table_tools import (
    COLUMNS,
    ROWS,
    _aggregate,
    _entry,
    _tools,
)
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import _Thread
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

TOOLS = "swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools"
COUNT = [{"function": "count"}]
ANOTHER_PART = ["orders/longer.xlsx", "longer.xlsx (partly read)", "Paper", "3", "yes"]


async def _kept(locale: str = "en") -> _Thread:
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry(locale=locale))
    return thread


def _notices(tools: ExtractedTableTools) -> list[Any]:
    return tools.context.displayer.display_notice.await_args_list


@pytest.mark.asyncio
async def test_figures_over_a_document_read_in_part_show_a_notice_naming_it():
    tools = _tools()

    result = await _aggregate(await _kept(), (COLUMNS, ROWS), tools=tools, measures=COUNT)

    tools.context.displayer.display_notice.assert_awaited_once_with(
        NoticeKind.PARTLY_READ_DOCUMENTS,
        "These documents were read only in part, so rows may be missing from the table:",
        items=["orders/long.xlsx"],
        severity=NoticeSeverity.WARNING,
        hint=None,
    )
    assert "1 of the counted rows come from documents read only in part: rows may be missing." in result
    assert "The user is already shown which documents" in result
    assert "Tell the user" not in result


@pytest.mark.asyncio
async def test_rows_read_from_such_a_document_show_the_notice_too():
    tools = _tools()

    with (
        patch(f"{TOOLS}.ThreadContext.for_topic", return_value=await _kept()),
        patch(f"{TOOLS}.ExtractionFileStore.read_table", AsyncMock(return_value=(COLUMNS, ROWS))),
    ):
        result = await tools.read_extracted_table_rows()

    assert [notice.kwargs["items"] for notice in _notices(tools)] == [["orders/long.xlsx"]]
    assert "The user is already shown which documents" in result


@pytest.mark.asyncio
async def test_figures_over_documents_read_whole_show_no_notice():
    tools = _tools()

    result = await _aggregate(
        await _kept(),
        (COLUMNS, ROWS),
        tools=tools,
        measures=COUNT,
        where=[{"column": "Item", "operator": "equals", "value": "Tonique"}],
    )

    assert _notices(tools) == []
    assert "read only in part" not in result


@pytest.mark.asyncio
async def test_calls_with_other_conditions_in_one_answer_show_one_notice_for_the_table():
    tools, thread = _tools(), await _kept()

    for item in ("Toner 400 ml", "Paper"):
        await _aggregate(
            thread,
            (COLUMNS, [*ROWS, ANOTHER_PART]),
            tools=tools,
            measures=COUNT,
            where=[{"column": "Item", "operator": "equals", "value": item}],
        )

    assert [notice.kwargs["items"] for notice in _notices(tools)] == [["orders/long.xlsx", "orders/longer.xlsx"]]


@pytest.mark.asyncio
async def test_a_long_list_of_documents_is_shortened_and_says_so():
    tools = _tools()
    rows = [[f"p/{n:02}.pdf", f"{n:02}.pdf (partly read)", "Toner", "1", "yes"] for n in range(DOCUMENTS_NAMED + 3)]

    await _aggregate(await _kept(), (COLUMNS, [*rows, *rows]), tools=tools, measures=COUNT)

    items = _notices(tools)[0].kwargs["items"]
    assert items == [*(row[0] for row in rows[:DOCUMENTS_NAMED]), "and 3 more"]


@pytest.mark.asyncio
async def test_a_table_kept_in_another_language_is_read_in_it_and_the_notice_speaks_the_users():
    tools = _tools()
    german = AgentLocaleHandler("de")
    path, file = (german(f"agent.record_extraction.table.{key}") for key in ("path", "filename"))
    rows = [["v/lang.pdf", f"lang.pdf {german('agent.record_extraction.table.partly_read')}", "Hooli"]]

    await _aggregate(await _kept("de"), ([path, file, "Lieferant"], rows), tools=tools, measures=COUNT)

    (notice,) = _notices(tools)
    assert notice.args[1].startswith("These documents were read only in part")
    assert notice.kwargs["items"] == ["v/lang.pdf"]


@pytest.mark.asyncio
async def test_a_run_another_agent_called_is_not_told_that_its_user_saw_the_notice():
    run = _Thread()
    await run.set("delegated_by", {"tool_call_id": "call-1"})
    tools = _tools(run_context=run)

    result = await _aggregate(await _kept(), (COLUMNS, ROWS), tools=tools, measures=COUNT)

    assert "read only in part: rows may be missing." in result
    assert "already shown" not in result
