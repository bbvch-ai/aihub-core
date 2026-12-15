"""How the OpenWebUI pipe hands a finished answer to Open WebUI: as output items, each thought a reasoning item and each
tool call a call and its output apart from the answer text, so editing an answer shows only the answer as text."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _answered_after_thinking(pipe: Any) -> Any:
    state = pipe.StreamingStateManager()
    state.start_thinking_block("Checking whether this is a question about me\n")
    state.append_to_current_block("Thinking of a title for this conversation\n")
    state.start_text_block("Hello Thu! I'm your rose flower specialist.")
    state.finalize_all_blocks()
    return state


def _texts(item: dict[str, Any]) -> str:
    return "".join(part["text"] for part in item["content"])


def test_a_thought_becomes_a_reasoning_item_apart_from_the_answer(pipe: Any) -> None:
    items = _answered_after_thinking(pipe).to_output_items()

    assert [item["type"] for item in items] == ["reasoning", "message"]
    assert _texts(items[0]) == "Checking whether this is a question about me\nThinking of a title for this conversation"
    assert items[0]["status"] == "completed"
    assert _texts(items[1]) == "Hello Thu! I'm your rose flower specialist."
    assert "<details" not in _texts(items[1])


def _weather_answer(pipe: Any) -> Any:
    state = pipe.StreamingStateManager()
    state.start_thinking_block("Looking up the weather")
    state.start_tool_block("c1", "get_weather", {"city": "Zürich"})
    state.complete_tool_block("c1", "Sunny")
    state.start_text_block("It is sunny in Zurich.")
    state.finalize_all_blocks()
    return state


def test_a_tool_call_becomes_a_call_and_its_output_apart_from_the_answer(pipe: Any) -> None:
    items = _weather_answer(pipe).to_output_items()

    assert [item["type"] for item in items] == ["reasoning", "function_call", "function_call_output", "message"]
    call, output = items[1], items[2]
    assert (call["call_id"], call["name"], call["status"]) == ("c1", "get_weather", "completed")
    assert json.loads(call["arguments"]) == {"city": "Zürich"}
    assert (output["call_id"], output["status"], output["output"]) == (
        "c1",
        "completed",
        [{"type": "input_text", "text": "Sunny"}],
    )
    assert _texts(items[3]) == "It is sunny in Zurich."
    assert "<details" not in _texts(items[3])


def test_a_tool_without_a_result_still_carries_an_output(pipe: Any) -> None:
    """Open WebUI runs a call it finds no output for as one of its own tools."""
    state = pipe.StreamingStateManager()
    state.start_tool_block("c1", "search", {"query": "roses"})
    state.start_text_block("I could not finish the search.")
    state.finalize_all_blocks()

    items = state.to_output_items()

    calls = [item["call_id"] for item in items if item["type"] == "function_call"]
    outputs = [item for item in items if item["type"] == "function_call_output"]
    assert calls == [output["call_id"] for output in outputs] == ["c1"]
    assert outputs[0]["status"] == "incomplete"
    assert outputs[0]["output"] == [{"type": "input_text", "text": pipe.ToolBlock.NO_RESULT}]


def test_a_tool_output_lists_the_steps_of_the_agent_it_asked(pipe: Any) -> None:
    state = pipe.StreamingStateManager()
    state.start_tool_block("c1", "ask_agent", {})
    state.add_tool_step("c1", "Searching")
    state.complete_tool_block("c1", "Found it")
    state.finalize_all_blocks()

    output = next(item for item in state.to_output_items() if item["type"] == "function_call_output")

    assert output["output"][0]["text"] == "Steps: Searching\n\nFound it"


def test_text_between_two_thoughts_keeps_its_place(pipe: Any) -> None:
    state = pipe.StreamingStateManager()
    state.start_thinking_block("First thought")
    state.start_tool_block("c1", "search", {})
    state.start_thinking_block("Second thought")
    state.start_text_block("Answer")
    state.finalize_all_blocks()

    items = state.to_output_items()

    assert [item["type"] for item in items] == [
        "reasoning",
        "function_call",
        "function_call_output",
        "reasoning",
        "message",
    ]
    assert [_texts(item) for item in items[3:]] == ["Second thought", "Answer"]


def test_the_next_turn_passes_on_only_the_answer_text_of_a_tool_answer(pipe: Any) -> None:
    """Open WebUI replays a stored answer's tool calls as an assistant turn per round and a tool message per result."""
    replayed = [
        {"role": "user", "content": "Weather in Zurich?"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "function": {"name": "get_weather"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "Sunny, and the whole fetched page"},
        {"role": "assistant", "content": "It is sunny in Zurich."},
        {"role": "user", "content": "And tomorrow?"},
    ]

    converted = pipe.MessageConverter.convert_to_event_format(replayed)

    assert [(message["role"], [block["text"] for block in message["blocks"]]) for message in converted] == [
        ("user", ["Weather in Zurich?"]),
        ("assistant", ["It is sunny in Zurich."]),
        ("user", ["And tomorrow?"]),
    ]


def test_answer_text_written_before_a_tool_round_joins_the_answer(pipe: Any) -> None:
    replayed = [
        {"role": "user", "content": "Extract the invoices"},
        {"role": "assistant", "content": "Table of 3 rows", "tool_calls": [{"id": "c1"}]},
        {"role": "tool", "tool_call_id": "c1", "content": "done"},
        {"role": "assistant", "content": "Here they are."},
    ]

    converted = pipe.MessageConverter.convert_to_event_format(replayed)

    assert [message["role"] for message in converted] == ["user", "assistant"]
    assert [block["text"] for block in converted[1]["blocks"]] == ["Table of 3 rows", "Here they are."]


def test_an_answer_without_thinking_is_one_message(pipe: Any) -> None:
    state = pipe.StreamingStateManager()
    state.start_text_block("Just the answer")
    state.finalize_all_blocks()

    assert [(item["type"], _texts(item)) for item in state.to_output_items()] == [("message", "Just the answer")]


@pytest.mark.asyncio
async def test_a_streamed_answer_reaches_open_webui_as_indexed_output_items(pipe: Any) -> None:
    state = _answered_after_thinking(pipe)

    events = [event async for event in pipe.Pipe._finished_answer(state, True)]

    assert [event["type"] for event in events] == ["response.output_item.done"] * 2
    assert [event["output_index"] for event in events] == [0, 1]
    assert [event["item"]["type"] for event in events] == ["reasoning", "message"]


def test_an_unstreamed_answer_stays_html(pipe: Any) -> None:
    state = _answered_after_thinking(pipe)

    assert pipe.Pipe._finished_answer(state, False) == state.serialize_to_html()
