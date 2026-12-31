"""The status line keeps moving while an agent works: short texts that fit what it last reported, never beside an
answer, and never the cost of a model call."""

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from swiss_ai_hub.core.i18n.locale_string import LOCALES

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
PIPE_PATH = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]
OPEN_WEBUI_MODULES += ["open_webui.models.notes", "open_webui.models.access_grants", "open_webui.models.folders"]
OPEN_WEBUI_MODULES += ["open_webui.utils.misc", "open_webui.utils.access_control"]
OPEN_WEBUI_MODULES += ["open_webui.utils.access_control.folders"]

COST = {"_event_name": "LLMCostEvent", "_parent_event_names": ["LLMCostEvent", "CostEvent", "DisplayEvent"]}
CHUNK = {"_event_name": "ChunkEvent", "_parent_event_names": ["ChunkEvent", "DisplayEvent"], "content": "Hello"}
RESULT = {"_event_name": "ToolResultEvent", "_parent_event_names": ["ToolResultEvent"]}


def _tool(name: str) -> dict[str, Any]:
    return {"_event_name": "ToolEvent", "_parent_event_names": ["ToolEvent", "DisplayEvent"], "name": name}


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://s3")
    spec = importlib.util.spec_from_file_location("aihub_pipeline", PIPE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Line:
    """A status line on a clock the test moves; `wait` ticks once a second, as the pipe does."""

    def __init__(self, pipe: Any, locale: str = "en", agent_class: str = "UniversalAgent") -> None:
        self.now = 0.0
        self.shown: list[str] = []
        self.status = pipe.LivelyStatus(self._emit, locale, agent_class, clock=lambda: self.now)
        self.texts = {stage: by_locale[locale] for stage, by_locale in pipe.LivelyStatus.TEXTS.items()}

    async def _emit(self, event: dict[str, Any]) -> None:
        if event["type"] == "status":
            self.shown.append(event["data"].get("description"))

    async def wait(self, seconds: int) -> list[str]:
        before = len(self.shown)
        for _ in range(seconds):
            self.now += 1
            await self.status._tick()
        return self.shown[before:]


@pytest.mark.parametrize("locale", LOCALES)
def test_every_stage_has_different_texts_in_every_language(pipe: Any, locale: str) -> None:
    for by_locale in pipe.LivelyStatus.TEXTS.values():
        assert len(by_locale[locale]) > 1
        assert len(set(by_locale[locale])) == len(by_locale[locale])


@pytest.mark.asyncio
async def test_the_texts_change_during_one_long_model_call_without_repeating(pipe: Any) -> None:
    line = _Line(pipe)

    shown = await line.wait(24)

    assert len(shown) == 4
    assert set(shown) == set(line.texts["starting"])


@pytest.mark.parametrize(
    ("event", "stage"),
    [
        pytest.param(COST, "thinking", id="a finished model call"),
        pytest.param(_tool("search_knowledge"), "searching", id="search"),
        pytest.param(_tool("list_knowledge_documents"), "searching", id="list"),
        pytest.param(_tool("read_knowledge_document"), "reading", id="read"),
        pytest.param(_tool("extract_records"), "reading", id="extract"),
        pytest.param(_tool("ask_agent"), "thinking", id="another agent"),
        pytest.param(_tool("update_thread"), "thinking", id="a name that only contains read"),
        pytest.param(RESULT, "results", id="a tool's result"),
    ],
)
@pytest.mark.asyncio
async def test_the_text_fits_what_the_agent_last_reported(pipe: Any, event: dict[str, Any], stage: str) -> None:
    line = _Line(pipe)

    await line.status.follow(event)

    assert set(await line.wait(12)) <= set(line.texts[stage])


@pytest.mark.asyncio
async def test_the_data_extraction_agent_reads_once_it_has_started(pipe: Any) -> None:
    line = _Line(pipe, agent_class="KnowledgeExtractionAgent")

    await line.status.follow(COST)

    assert set(await line.wait(12)) <= set(line.texts["reading"])


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"description": "Search Knowledge", "done": False}, id="tool"),
        pytest.param({"action": "knowledge_search", "query": "notice period", "done": True}, id="knowledge search"),
        pytest.param(
            {"action": "web_search_queries_generated", "queries": ["notice period"], "done": False}, id="web search"
        ),
    ],
)
@pytest.mark.asyncio
async def test_what_the_agent_says_itself_stays_for_a_while(pipe: Any, data: dict[str, Any]) -> None:
    line = _Line(pipe)
    await line.status.emit({"type": "status", "data": data})

    assert await line.wait(5) == []
    assert len(await line.wait(1)) == 1


@pytest.mark.asyncio
async def test_a_long_wait_is_named_and_changes_rarely(pipe: Any) -> None:
    line = _Line(pipe)
    await line.wait(33)

    shown = await line.wait(60)

    assert 2 <= len(shown) <= 3
    assert set(shown) <= set(line.texts["waiting"])


@pytest.mark.parametrize("name", ["ChunkEvent", "HumanInTheLoopRequestEvent", "StopEvent"])
@pytest.mark.asyncio
async def test_a_text_leaves_when_the_answer_or_a_question_arrives(pipe: Any, name: str) -> None:
    line = _Line(pipe)
    await line.wait(3)

    await line.status.follow({"_event_name": name, "_parent_event_names": [name]})
    await line.status.follow(COST)

    assert line.shown[-1] == ""
    assert await line.wait(60) == []


@pytest.mark.asyncio
async def test_a_tool_called_after_some_text_brings_the_texts_back(pipe: Any) -> None:
    line = _Line(pipe)
    await line.status.follow(CHUNK)

    await line.status.follow(_tool("search_web"))

    assert set(await line.wait(6)) <= set(line.texts["searching"])


@pytest.mark.asyncio
async def test_a_text_still_being_sent_never_lands_after_the_answer_starts(
    pipe: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pipe.LivelyStatus, "CHANGE_SECONDS", 0.0)
    sending = asyncio.Event()
    shown: list[str] = []

    async def slow_for_texts(event: dict[str, Any]) -> None:
        if event["data"]["description"]:
            sending.set()
            await asyncio.sleep(0.05)
        shown.append(event["data"]["description"])

    async with pipe.LivelyStatus(slow_for_texts, "en", "UniversalAgent") as status:
        await sending.wait()
        await status.follow(CHUNK)

    assert len(shown) == 2
    assert shown[-1] == ""


@pytest.mark.asyncio
async def test_the_texts_return_once_the_user_confirmed_in_a_dialog(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer opens a stream of its own, in which the run goes on."""
    monkeypatch.setattr(pipe.LivelyStatus, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(pipe.LivelyStatus, "CHANGE_SECONDS", 0.02)
    topic = {"agent_class": "RAGAgent", "agent_id": "hr", "display_id": "d1", "event_name": "Response"}
    names = {"_event_name": "HumanInTheLoopRequestEvent", "_parent_event_names": ["HumanInTheLoopRequestEvent"]}
    request = {**names, "question": "Continue?", "hitl_type": "confirmation", "topic": topic}
    streams = 0

    async def body(first: bool):
        if first:
            yield f"data: {json.dumps(request)}\n\n".encode()
        else:
            await asyncio.sleep(0.1)
        yield b"data: [DONE]\n\n"

    def respond(_request: httpx.Request) -> httpx.Response:
        nonlocal streams
        streams += 1
        return httpx.Response(200, content=body(streams == 1))

    client = httpx.AsyncClient
    monkeypatch.setattr(pipe.httpx, "AsyncClient", lambda **_: client(transport=httpx.MockTransport(respond)))
    after_answer: list[str] = []

    async def emit(event: dict[str, Any]) -> None:
        if event["type"] == "status" and streams == 2:
            after_answer.append(event["data"]["description"])

    service = pipe.StreamingService("http://api", MagicMock(), 10)
    confirm = AsyncMock(return_value=True)
    await service.stream_response(
        "RAGAgent", "hr", "UserMessageEvent", {}, {}, "t1", "d1", emit, confirm, pipe.StreamingStateManager()
    )

    assert set(after_answer) & set(pipe.LivelyStatus.TEXTS["starting"]["en"])


async def _stream(pipe: Any, monkeypatch: pytest.MonkeyPatch, lines: list[tuple[float, dict[str, Any]]]) -> list[str]:
    """A whole run through the pipe's streaming, each event after its delay in seconds."""
    monkeypatch.setattr(pipe.LivelyStatus, "TICK_SECONDS", 0.01)
    monkeypatch.setattr(pipe.LivelyStatus, "CHANGE_SECONDS", 0.02)

    async def body():
        for delay, event in lines:
            await asyncio.sleep(delay)
            yield f"data: {json.dumps(event)}\n\n".encode()
        yield b"data: [DONE]\n\n"

    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=body()))
    client = httpx.AsyncClient
    monkeypatch.setattr(pipe.httpx, "AsyncClient", lambda **_: client(transport=transport))
    shown: list[str] = []

    async def emit(event: dict[str, Any]) -> None:
        if event["type"] == "status":
            shown.append(event["data"]["description"])

    service = pipe.StreamingService("http://api", MagicMock(), 10)
    completed = await service.stream_response(
        "RAGAgent", "hr", "UserMessageEvent", {}, {}, "t1", "d1", emit, AsyncMock(), pipe.StreamingStateManager()
    )
    assert completed
    await asyncio.sleep(0.1)
    return shown


@pytest.mark.asyncio
async def test_a_run_shows_texts_until_its_answer_and_nothing_after(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    cost = {**COST, "display_description": {"en": "Costs have been incurred"}}

    shown = await _stream(pipe, monkeypatch, [(0.1, cost), (0.1, CHUNK), (0.1, cost)])

    texts = {text for by_locale in pipe.LivelyStatus.TEXTS.values() for text in by_locale["en"]}
    assert len(shown) > 2
    assert set(shown[:-1]) <= texts
    assert shown[-1] == ""


@pytest.mark.asyncio
async def test_a_text_that_cannot_be_shown_never_breaks_the_run(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipe.LivelyStatus, "_next_text", MagicMock(side_effect=RuntimeError("socket gone")))

    assert await _stream(pipe, monkeypatch, [(0.1, COST), (0.0, CHUNK)]) == []
