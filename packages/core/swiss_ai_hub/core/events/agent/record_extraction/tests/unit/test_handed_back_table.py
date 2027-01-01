from swiss_ai_hub.core.events.agent.control.stop.stop_event import StopEvent
from swiss_ai_hub.core.events.agent.record_extraction.handed_back_table import PREVIEW_BYTES, HandedBackTable
from swiss_ai_hub.core.events.agent.record_extraction.records_extracted_event import RecordsExtractedEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
from swiss_ai_hub.core.events.base_event import BaseEvent
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_file import ExtractedTableFile
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_table_markup import ExtractedTableMarkup

FILE = ExtractedTableFile(bucket="agent-files", key="record-extraction/x1/t.csv", filename="t.csv", size=9, row_count=3)


def _extracted(**fields) -> RecordsExtractedEvent:
    return RecordsExtractedEvent(
        **{
            "extraction_id": "x1",
            "columns": ["File", "Amount"],
            "table": "| File | Amount |\n| --- | --- |\n| a.pdf | 1 |",
            "file": FILE,
            "summary": "3 rows from 2 files.",
            "sums": "Amount: 6",
            "unit_columns": ["Currency"],
            "file_count": 2,
            "row_count": 1,
            "total_row_count": 3,
            "sample": True,
            "matches_may_be_missing": True,
            "tool_call_id": "callee-call",
        }
        | fields
    )


def test_an_extraction_without_a_file_hands_nothing_back():
    assert HandedBackTable.of(_extracted(file=None, table="")) is None


def test_the_asking_run_gets_the_extraction_under_its_own_tool_call():
    handed = HandedBackTable.of(_extracted())

    again = handed.to_extracted("caller-call")

    expected = _extracted(tool_call_id="caller-call")
    assert again.model_dump(exclude={"event_id", "created_at"}) == expected.model_dump(
        exclude={"event_id", "created_at"}
    )


def test_a_stop_event_carries_the_table_through_serialization():
    stop = LLMStopEvent(handed_back_table=HandedBackTable.of(_extracted()))

    restored = BaseEvent.deserialize_event(stop.model_dump(mode="json"))

    assert isinstance(restored, LLMStopEvent)
    assert restored.handed_back_table == stop.handed_back_table


def test_a_stop_event_hands_back_no_table_by_default():
    assert StopEvent().handed_back_table is None


def test_a_long_preview_is_cut_to_its_first_rows_and_marked_with_how_many_it_keeps():
    rows = "\n".join(f"| {'x' * 400}-{index} | {index} |" for index in range(100))
    table = ExtractedTableMarkup.wrap(f"| File | Amount |\n| --- | --- |\n{rows}", 100)

    handed = HandedBackTable.of(_extracted(table=table, row_count=100))

    assert 0 < handed.row_count < 100
    assert len(handed.table.encode()) <= PREVIEW_BYTES + 200
    assert f'"rows={handed.row_count}"' in handed.table
    assert f"-{handed.row_count - 1} |" in handed.table
    assert f"-{handed.row_count} |" not in handed.table
    assert (
        ExtractedTableMarkup.condensed(handed.table)
        == f"[A table of {handed.row_count} extracted rows was shown here.]"
    )


def test_a_short_preview_is_handed_back_as_it_is():
    extracted = _extracted()

    assert (HandedBackTable.of(extracted).table, HandedBackTable.of(extracted).row_count) == (extracted.table, 1)
