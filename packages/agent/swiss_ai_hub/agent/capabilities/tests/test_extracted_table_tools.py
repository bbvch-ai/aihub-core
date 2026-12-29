from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from llama_index.core.utils import get_tokenizer
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import ExtractedTableFile
from swiss_ai_hub.core.i18n import LocaleString
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.agent_tools.agent_tool_fields import AgentToolFields
from swiss_ai_hub.agent.capabilities.agent_tools.agent_tools_config import AgentToolsConfig
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    READ_EXTRACTED_TABLE_ROWS_TOOL,
    ExtractedTableTools,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import TABLES_KEPT, ExtractedTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import TableAggregation
from swiss_ai_hub.agent.capabilities.tests.test_record_extraction_capability import (
    LoopTableConfig,
    T,
    _config,
    _Thread,
)
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig

TOOLS = "swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools"
TOPIC = AgentInstanceTopic(
    agent_class="TableAgent",
    agent_id="tables",
    thread_id="t1",
    display_id="d1",
    run_id="r1",
    event_type="control_event",
    event_name="ToolCallApprovedEvent",
    event_id="e1",
)
COLUMNS = ["Path", "File", "Item", "Quantity", "Match"]
ROWS = [
    ["orders/a.xlsx", "a.xlsx", "Toner 125 ml", "15", "yes"],
    ["orders/long.xlsx", "long.xlsx (partly read)", "Toner 400 ml", "18", "unsure, please check"],
    ["orders/b.xlsx", "b.xlsx", "Tonique", "9", "yes"],
]


def _entry(extraction_id: str = "x1", sample: bool = False, locale: str = "en") -> ExtractedTableEntry:
    file = ExtractedTableFile(
        bucket="agent-files",
        key=f"record-extraction/{extraction_id}/t.csv",
        filename=f"{extraction_id}.csv",
        size=1,
        row_count=1,
    )
    return ExtractedTableEntry(extraction_id=extraction_id, file=file, sample=sample, locale=locale)


def _tools(
    knowledge_documents: bool = True, config: AgentConfig | None = None, run_context: _Thread | None = None
) -> ExtractedTableTools:
    config = config or _config()
    config.knowledge_documents.enabled = knowledge_documents
    run_context = run_context or _Thread()
    run_context.redis = MagicMock()
    context = ToolContext(
        agent_config=config,
        displayer=MagicMock(spec=EventDisplayer),
        t=T,
        topic=TOPIC,
        run_context=run_context,
    )
    return ExtractedTableTools(context)


async def _aggregate(
    thread: _Thread,
    stored: Any,
    config: AgentConfig | None = None,
    tools: ExtractedTableTools | None = None,
    run_context: _Thread | None = None,
    **arguments: Any,
) -> str:
    with (
        patch(f"{TOOLS}.ThreadContext.for_topic", return_value=thread),
        patch(f"{TOOLS}.ExtractionFileStore.read_table", AsyncMock(return_value=stored)),
    ):
        tools = tools or _tools(config=config, run_context=run_context)
        return await tools.aggregate_extracted_table(**arguments)


@pytest.mark.asyncio
async def test_the_newest_table_of_the_thread_is_kept_first_and_only_a_few():
    thread = _Thread()
    for index in range(TABLES_KEPT + 1):
        await ExtractedTables.add(thread, "tables", _entry(f"x{index}"))
    await ExtractedTables.add(thread, "tables", _entry("x3"))

    kept = await ExtractedTables.load(thread, "tables")

    assert [entry.extraction_id for entry in kept] == ["x3", "x5", "x4", "x2", "x1"]
    assert await ExtractedTables.load(thread, "another-profile") == []


def test_a_table_is_found_by_id_or_file_name_and_the_newest_by_default():
    entries = [_entry("x2"), _entry("x1")]

    assert ExtractedTables.find(entries, None).extraction_id == "x2"
    assert ExtractedTables.find(entries, "x1.csv").extraction_id == "x1"
    with pytest.raises(LookupError, match="x2 \\(x2.csv\\), x1 \\(x1.csv\\)"):
        ExtractedTables.find(entries, "x9")
    with pytest.raises(LookupError, match="No table was extracted"):
        ExtractedTables.find([], None)


@pytest.mark.asyncio
async def test_the_tool_computes_over_the_stored_rows_and_says_what_it_cannot_vouch_for():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    result = await _aggregate(
        thread,
        (COLUMNS, ROWS),
        measures=[{"function": "sum", "column": "quantity"}],
        where=[{"column": "Item", "operator": "matches", "value": "^toner"}],
    )

    assert result.startswith(
        'Table x1.csv (id x1): 3 rows in the table, 2 meet the conditions (Item matches "^toner").'
    )
    assert "| 33 |" in result
    assert "1 of the counted rows are marked unsure" in result
    assert "1 of the counted rows come from documents read only in part" in result
    assert "only a sample" not in result


@pytest.mark.parametrize("group_by", [None, ["Item", "File"]])
@pytest.mark.asyncio
async def test_what_the_answer_must_pass_on_stands_before_the_figures_a_long_result_is_cut_from(
    group_by: list[str] | None,
):
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry(sample=True))

    result = await _aggregate(
        thread, (COLUMNS, ROWS), measures=[{"function": "sum", "column": "Quantity"}], group_by=group_by
    )

    before = result.split("\n| ")[0]
    assert "only a sample of the selection" in before
    assert "1 of the counted rows are marked unsure" in before
    assert "1 of the counted rows come from documents read only in part" in before
    assert "No conditions were given" in before


@pytest.mark.parametrize(
    ("cap", "least", "most"), [(1_000, 50, 60), (4_000, 61, 100), (16_000, 400, 400)], ids=["low", "default", "high"]
)
@pytest.mark.asyncio
async def test_a_profile_with_a_higher_cap_on_results_lists_more_groups(cap: int, least: int, most: int):
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())
    rows = [["orders/a.xlsx", "a.xlsx", f"Toner {number}", "1", "yes"] for number in range(400)]
    config = LoopTableConfig(**_config().model_dump(), tool_loop=ToolLoopConfig(max_result_tokens=cap))

    result = await _aggregate(
        thread, (COLUMNS, rows), config=config, measures=[{"function": "count"}], group_by=["Item"]
    )

    assert least <= result.count("| Toner ") <= most
    assert len(get_tokenizer()(result)) <= cap


@pytest.mark.asyncio
async def test_a_sample_without_a_row_that_meets_the_conditions_is_still_said_to_be_one():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry(sample=True))

    result = await _aggregate(
        thread,
        (COLUMNS, ROWS),
        measures=[{"function": "count"}],
        where=[{"column": "Item", "operator": "equals", "value": "Shampoo"}],
    )

    assert "only a sample of the selection" in result
    assert "No row meets the conditions." in result


@pytest.mark.parametrize(
    ("measure", "where", "said"),
    [
        ({"function": "sum", "column": "Quantity"}, None, True),
        ({"function": "sum", "column": "Quantity"}, [{"column": "Item", "operator": "contains", "value": "t"}], False),
        ({"function": "count"}, None, False),
    ],
)
@pytest.mark.asyncio
async def test_a_total_without_conditions_says_it_covers_the_whole_table(
    measure: dict[str, str], where: list[dict[str, str]] | None, said: bool
):
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    result = await _aggregate(thread, (COLUMNS, ROWS), measures=[measure], where=where)

    assert ("No conditions were given, so these figures cover all 3 rows" in result) is said


@pytest.mark.asyncio
async def test_totals_per_group_without_conditions_are_usable_where_the_group_holds_only_rows_asked_for():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    result = await _aggregate(
        thread, (COLUMNS, ROWS), measures=[{"function": "sum", "column": "Quantity"}], group_by=["Item"]
    )

    assert "the groups together cover all 3 rows" in result
    assert "answer only a question about the whole table" not in result


@pytest.mark.asyncio
async def test_a_table_written_in_another_language_is_still_read_for_its_markers():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry(locale="de"))
    columns = ["Pfad", "Datei", "Item", "Quantity", "Treffer"]
    rows = [
        ["v/a.xlsx", "a.xlsx (teilweise gelesen)", "Toner", "15", "unsicher, bitte prüfen"],
        ["v/b.xlsx", "b.xlsx", "Toner", "3", "ja"],
    ]

    result = await _aggregate(thread, (columns, rows), measures=[{"function": "sum", "column": "Quantity"}])

    assert "| 18 |" in result
    assert "1 of the counted rows are marked unsure" in result
    assert "1 of the counted rows come from documents read only in part" in result


@pytest.mark.asyncio
async def test_a_sample_is_said_to_be_one():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry(sample=True))

    result = await _aggregate(thread, (["Quantity"], [["1"]]), measures=[{"function": "count"}])

    assert "only a sample of the selection" in result


@pytest.mark.asyncio
async def test_an_expired_table_is_to_be_told_to_the_user_and_extracted_again():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    with pytest.raises(LookupError, match="expired from storage.*Say so in your answer.*extract the rows again"):
        await _aggregate(thread, None, measures=[{"function": "count"}])


@pytest.mark.asyncio
async def test_figures_of_the_table_extracted_in_place_of_an_expired_one_tell_the_user_so():
    thread, run_context = _Thread(), _Thread()
    await ExtractedTables.add(thread, "tables", _entry("x1"))
    with pytest.raises(LookupError):
        await _aggregate(thread, None, run_context=run_context, measures=[{"function": "count"}])
    await ExtractedTables.add(thread, "tables", _entry("x2"))

    result = await _aggregate(thread, (COLUMNS, ROWS), run_context=run_context, measures=[{"function": "count"}])
    next_answer = await _aggregate(thread, (COLUMNS, ROWS), run_context=_Thread(), measures=[{"function": "count"}])

    assert "Tell the user in your answer, in their language: the file of the earlier table x1.csv (1 rows) is" in result
    assert "gone" not in next_answer


def test_a_profile_without_knowledge_documents_offers_no_aggregation():
    assert _tools().spec_functions == [AGGREGATE_EXTRACTED_TABLE_TOOL, READ_EXTRACTED_TABLE_ROWS_TOOL]
    assert _tools(knowledge_documents=False).spec_functions == []


def test_a_profile_that_may_ask_agents_offers_aggregation_over_the_tables_they_hand_back():
    class AskingConfig(AgentToolFields, AgentConfig):
        pass

    def asking(agent_tools: AgentToolsConfig | None) -> AskingConfig:
        return AskingConfig(
            agent_id="asking",
            name=LocaleString(en="Asking"),
            description=LocaleString(en="Asking"),
            agent_tools=agent_tools,
        )

    assert ExtractedTableTools.offered_for(asking(AgentToolsConfig()))
    assert not ExtractedTableTools.offered_for(asking(None))


@pytest.mark.asyncio
async def test_a_total_over_a_date_range_says_which_rows_it_could_not_place():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())
    rows = [["2025-06-30", "10"], ["28.07.2025", "20"], ["2025-09-30", "30"], ["", "40"], ["03/08/2025", "50"]]
    where = [
        {"column": "Invoice date", "operator": "at_least", "value": "2025-07-01"},
        {"column": "Invoice date", "operator": "at_most", "value": "2025-09-30"},
    ]

    result = await _aggregate(
        thread, (["Invoice date", "Total"], rows), measures=[{"function": "sum", "column": "Total"}], where=where
    )

    assert "5 rows in the table, 2 meet the conditions" in result
    assert "| 50 |" in result
    assert "2 rows meeting the other conditions are left out: Invoice date holds nothing" in result
    assert '(empty; "03/08/2025")' in result


@pytest.mark.asyncio
async def test_what_the_answer_must_say_outlives_the_cut_of_a_result_with_many_groups():
    thread, run_context = _Thread(), _Thread()
    await ExtractedTables.add(thread, "tables", _entry())
    await LostTables.add(run_context, _entry("old"))
    rows = [[f"Supplier {number}", "2025-07-01"] for number in range(60)] + [["Supplier", ""]]

    result = await _aggregate(
        thread,
        (["Supplier", "Date"], rows),
        run_context=run_context,
        measures=[{"function": "count"}],
        group_by=["Supplier"],
        where=[{"column": "Date", "operator": "at_least", "value": "2025-01-01"}],
    )
    kept = ToolLoop._cut(result, 200, get_tokenizer())

    assert "| Supplier 59 |" not in kept
    assert "is gone" in kept
    assert "1 row meeting the other conditions is left out" in kept


@pytest.mark.asyncio
async def test_the_rows_are_filtered_once_per_call_so_a_pattern_runs_within_one_budget():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())
    where = [{"column": "Item", "operator": "matches", "value": "^toner"}]

    with patch(f"{TOOLS}.TableAggregation.filtered", wraps=TableAggregation.filtered) as filtered:
        await _aggregate(thread, (COLUMNS, ROWS), measures=[{"function": "count"}], where=where)

    patterns = [call for call in filtered.call_args_list if any(c.operator == "matches" for c in call.args[2])]
    assert len(patterns) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("measures", "group_by"),
    [
        ([{"function": "sum", "column": "Colour"}], None),
        ([{"function": "count"}], ["Colour"]),
        ([{"function": "sum"}], None),
    ],
)
async def test_a_wrong_measure_or_group_fails_before_any_row_is_filtered(measures, group_by):
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())
    where = [{"column": "Item", "operator": "matches", "value": "^toner"}]

    with patch(f"{TOOLS}.TableAggregation.matching") as matching:
        with pytest.raises((LookupError, ValueError)):
            await _aggregate(thread, (COLUMNS, ROWS), measures=measures, group_by=group_by, where=where)

    matching.assert_not_called()


NUMBERED_COLUMNS = ["File", "File 2", "Address", "Address 2", "Quantity"]
NUMBERED_ROWS = [["a.xlsx", "HS-1", "Main St", "Floor 2", "3"], ["b.xlsx", "HS-1", "Main St", "Floor 3", "4"]]


@pytest.mark.asyncio
async def test_a_field_numbered_apart_from_the_file_column_is_never_guessed_from_its_own_name():
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    with pytest.raises(LookupError, match="could mean the column File or File 2"):
        await _aggregate(thread, (NUMBERED_COLUMNS, NUMBERED_ROWS), measures=[{"function": "count"}], group_by=["file"])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("group_by", "column"), [("File", "File"), ("File 2", "File 2"), ("file_2", "File 2"), ("address", "Address")]
)
async def test_a_column_named_as_the_table_shows_it_or_a_user_field_with_a_numbered_twin_is_found(group_by, column):
    thread = _Thread()
    await ExtractedTables.add(thread, "tables", _entry())

    result = await _aggregate(
        thread, (NUMBERED_COLUMNS, NUMBERED_ROWS), measures=[{"function": "count"}], group_by=[group_by]
    )

    assert f"| {column} | Rows |" in result
