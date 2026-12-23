"""What a user sees right after sending a message to an agent: a status naming the agent, in their language, before
the pipe uploads files or asks the API anything, so a slow turn never shows a blank answer."""

import importlib.util
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]
OPEN_WEBUI_MODULES += ["open_webui.models.notes", "open_webui.models.access_grants", "open_webui.models.folders"]
OPEN_WEBUI_MODULES += ["open_webui.utils.misc", "open_webui.utils.access_control"]
OPEN_WEBUI_MODULES += ["open_webui.utils.access_control.folders"]

MODEL = {"name": "Research Assistant"}
FILES = [{"type": "file", "id": "f1", "name": "Offer_A.pdf"}]


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://s3.test")
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Recorder:
    """Records the emitted statuses and the pipe's slow calls in the order they happen."""

    def __init__(self) -> None:
        self.steps: list[str] = []

    async def emit(self, event: dict[str, Any]) -> None:
        if event["type"] == "status":
            self.steps.append(f"status:{event['data']['description']}")

    def call(self, name: str, result: Any) -> AsyncMock:
        async def record(*_args: Any, **_kwargs: Any) -> Any:
            self.steps.append(name)
            return result

        return AsyncMock(side_effect=record)


async def _run_turn(
    pipe: Any,
    recorder: Recorder,
    *,
    files: list[dict[str, Any]] | None,
    language: str | None,
    chosen_language: str | None = None,
) -> None:
    instance = pipe.Pipe()
    instance._file_service.prepare_files_for_event = recorder.call("upload_files", ([], {}))
    instance._knowledge_reference_service.references_for_event = recorder.call("knowledge_references", [])
    instance._check_open_chat_hitl = recorder.call("open_hitl_check", None)
    instance._streaming_service.stream_response = recorder.call("stream", True)
    request = MagicMock()
    request.headers = {"Accept-Language": language} if language else {}
    await instance.pipe(
        body={"model": "aihub.RAGAgent.research", "messages": [{"role": "user", "content": "Compare these offers"}]},
        __user__={"id": "u1", "name": "Anna Muster", "email": "anna@example.com"},
        __metadata__={
            "chat_id": "local:abc",
            "message_id": "m1",
            "model": MODEL,
            "variables": {"{{USER_LANGUAGE}}": chosen_language},
        },
        __event_emitter__=recorder.emit,
        __event_call__=AsyncMock(),
        __request__=request,
        __files__=files,
    )


@pytest.mark.asyncio
async def test_should_name_the_agent_before_any_slow_call_when_files_are_attached(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=FILES, language="en-US,en;q=0.9")

    assert recorder.steps[:5] == [
        "status:Starting Research Assistant…",
        "status:Preparing your files…",
        "upload_files",
        "knowledge_references",
        "open_hitl_check",
    ]


@pytest.mark.asyncio
async def test_should_say_it_waits_for_the_agent_just_before_streaming(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=None, language=None)

    stream_index = recorder.steps.index("stream")
    assert recorder.steps[stream_index - 1] == "status:Waiting for Research Assistant…"


@pytest.mark.asyncio
async def test_should_not_mention_files_when_none_are_attached(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=None, language=None)

    assert "status:Preparing your files…" not in recorder.steps


@pytest.mark.asyncio
async def test_should_use_the_browser_language_when_it_is_supported(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=None, language="de-CH,de;q=0.9,en;q=0.8")

    assert recorder.steps[0] == "status:Research Assistant wird gestartet …"


@pytest.mark.asyncio
async def test_should_use_the_language_chosen_in_open_webui_when_the_browser_has_another(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=None, language="en-US,en;q=0.9", chosen_language="de-DE")

    assert recorder.steps[0] == "status:Research Assistant wird gestartet …"


@pytest.mark.parametrize(
    ("accept_language", "locale"),
    [
        ("fr-CH,fr;q=0.9", "fr"),
        ("it", "it"),
        ("es-ES,es;q=0.9,de;q=0.8", "de"),
        ("es-ES,es;q=0.9", "en"),
        ("", "en"),
        (None, "en"),
    ],
)
def test_should_pick_the_first_listed_language_that_is_supported(
    pipe: Any, accept_language: str | None, locale: str
) -> None:
    texts = pipe.PipeStatusTexts.for_request(accept_language, MODEL, "research")

    assert texts.locale == locale


def test_should_fall_back_to_the_agent_id_when_the_model_has_no_name(pipe: Any) -> None:
    texts = pipe.PipeStatusTexts.for_request("en", None, "research")

    assert texts.text("starting") == "Starting research…"


def test_should_have_every_text_in_every_supported_locale(pipe: Any) -> None:
    texts = pipe.PipeStatusTexts.TEXTS

    assert all(set(by_locale) == set(pipe.PipeStatusTexts.SUPPORTED_LOCALES) for by_locale in texts.values())


@pytest.mark.asyncio
async def test_should_say_the_response_is_completed_in_the_chosen_language(pipe: Any) -> None:
    recorder = Recorder()

    await _run_turn(pipe, recorder, files=None, language="en-US,en;q=0.9", chosen_language="de-DE")

    assert recorder.steps[-1] == "status:Antwort abgeschlossen"
