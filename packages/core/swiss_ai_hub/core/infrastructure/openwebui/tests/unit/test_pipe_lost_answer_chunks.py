"""An answer whose chunks never reached the pipe is put back from the run's stop event, which carries the whole answer,
so Open WebUI never stores only the agent's thinking for an answer the agent finished."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]

ANSWER = "Water the rose deeply twice a week. Water at the base in the morning."
WHOLE_ANSWER = "Water the rose deeply twice a week. Mulch it well. Water at the base in the morning."


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _thought(text: str) -> dict[str, Any]:
    return {"_event_name": "ThoughtEvent", "_parent_event_names": ["ThoughtEvent"], "reasoning_content": text}


def _chunk(text: str) -> dict[str, Any]:
    return {"_event_name": "ChunkEvent", "_parent_event_names": ["ChunkEvent"], "content": text}


def _tool_call() -> dict[str, Any]:
    return {"_event_name": "ToolEvent", "_parent_event_names": ["ToolEvent"], "name": "search", "tool_call_id": "c1"}


def _stop(answer: str) -> dict[str, Any]:
    return {
        "_event_name": "LLMStopEvent",
        "_parent_event_names": ["LLMStopEvent", "StopEvent", "DisplayEvent"],
        "output_messages": [{"role": "assistant", "content": answer}],
    }


def _rag_stop(answer: str | None) -> dict[str, Any]:
    return {
        "_event_name": "RAGSuccessStopEvent",
        "_parent_event_names": ["RAGSuccessStopEvent", "RAGStopEvent", "StopEvent", "DisplayEvent"],
        "answer": answer,
    }


def _plain_stop() -> dict[str, Any]:
    return {"_event_name": "StopEvent", "_parent_event_names": ["StopEvent", "DisplayEvent"]}


async def _streamed(pipe: Any, monkeypatch: pytest.MonkeyPatch, *events: dict[str, Any]) -> list[dict[str, Any]]:
    body = "".join(f"data: {json.dumps(event)}\n\n" for event in events) + "data: [DONE]\n\n"
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, text=body)), **kwargs
        ),
    )
    auth = pipe.AuthenticationService("s" * 64, "api-key")
    state_manager = pipe.StreamingStateManager()
    completed = await pipe.StreamingService("http://api", auth, 60).stream_response(
        "LLMWrappingAgent",
        "assistant",
        "UserMessageEvent",
        {"messages": []},
        auth.prepare_headers("Test User", "test.user@example.com"),
        "65f1c0ffee00000000000001",
        "65f1c0ffee00000000000002",
        AsyncMock(),
        AsyncMock(),
        state_manager,
    )
    assert completed
    return state_manager.to_output_items()


def _shape(items: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(item["type"], "".join(part.get("text", "") for part in item.get("content", []))) for item in items]


@pytest.mark.asyncio
async def test_an_answer_whose_chunks_were_all_lost_is_stored_from_the_stop_event(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(
        pipe,
        monkeypatch,
        _thought("Checking whether this is a question about me\n"),
        _thought("Thinking of a title for this conversation\n"),
        _stop(f"\n\n{ANSWER}"),
    )

    assert [item_type for item_type, _ in _shape(items)] == ["reasoning", "message"]
    assert _shape(items)[1] == ("message", ANSWER)


@pytest.mark.asyncio
async def test_an_answer_missing_a_chunk_in_the_middle_is_stored_whole(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(
        pipe,
        monkeypatch,
        _thought("Thinking\n"),
        _chunk("Water the rose deeply twice a week."),
        _chunk(" Water at the base in the morning."),
        _stop(WHOLE_ANSWER),
    )

    assert _shape(items)[-1] == ("message", WHOLE_ANSWER)


@pytest.mark.asyncio
async def test_an_answer_that_arrived_whole_is_left_as_streamed(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    items = await _streamed(
        pipe,
        monkeypatch,
        _thought("Thinking\n"),
        _chunk("\n"),
        _chunk("Water the rose deeply twice a week."),
        _chunk(" Water at the base in the morning."),
        _stop(f"\n{ANSWER}"),
    )

    assert _shape(items) == [("reasoning", "Thinking"), ("message", ANSWER)]


@pytest.mark.asyncio
async def test_streamed_text_the_run_rewrote_is_kept(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    items = await _streamed(pipe, monkeypatch, _chunk("Draft the agent showed while it worked."), _stop(ANSWER))

    assert _shape(items) == [("message", "Draft the agent showed while it worked.")]


@pytest.mark.asyncio
async def test_a_lost_answer_after_a_tool_call_comes_back_behind_the_tool_call(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(
        pipe,
        monkeypatch,
        _chunk("Let me search for that."),
        _tool_call(),
        _chunk("Water the rose deeply twice a week."),
        _stop(ANSWER),
    )

    shape = _shape(items)
    assert [item_type for item_type, _ in shape] == ["reasoning", "function_call", "function_call_output", "message"]
    assert shape[0] == ("reasoning", "Let me search for that.")
    assert ANSWER in shape[3][1]
    assert shape[3][1].count("Water the rose deeply twice a week.") == 1


@pytest.mark.asyncio
async def test_a_rag_answer_whose_chunks_were_all_lost_is_stored_from_its_stop_event(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(pipe, monkeypatch, _thought("Thinking\n"), _rag_stop(ANSWER))

    assert _shape(items) == [("reasoning", "Thinking"), ("message", ANSWER)]


@pytest.mark.asyncio
async def test_a_rag_answer_missing_a_chunk_in_the_middle_is_stored_whole(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(
        pipe,
        monkeypatch,
        _chunk("Water the rose deeply twice a week."),
        _chunk(" Water at the base in the morning."),
        _rag_stop(WHOLE_ANSWER),
    )

    assert _shape(items) == [("message", WHOLE_ANSWER)]


@pytest.mark.asyncio
async def test_a_called_agents_answer_is_not_stored_for_a_run_that_ends_without_one(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    items = await _streamed(pipe, monkeypatch, _thought("Asking another agent\n"), _stop(ANSWER), _plain_stop())

    assert _shape(items) == [("reasoning", "Asking another agent")]


@pytest.mark.asyncio
async def test_a_run_without_a_stop_event_keeps_what_was_streamed(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    items = await _streamed(pipe, monkeypatch, _thought("Thinking\n"), _chunk("Partial answer"))

    assert _shape(items) == [("reasoning", "Thinking"), ("message", "Partial answer")]
