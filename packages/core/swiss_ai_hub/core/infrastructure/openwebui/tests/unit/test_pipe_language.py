"""The language the API answers a turn in: the one the user chose in OpenWebUI, not the browser's.

OpenWebUI keeps its language setting in the browser's local storage and never changes the ``Accept-Language`` header, so
a German OpenWebUI in an English browser is only recognizable by the prompt variable it sends along with each chat.
The pipes import Open WebUI's own modules, which only exist inside that container, so they are stubbed to load them.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
FUNCTIONS = REPO_ROOT / "infra/deployment/templates/openwebui_functions"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]
OPEN_WEBUI_MODULES += ["open_webui.models.notes", "open_webui.models.access_grants", "open_webui.models.folders"]
OPEN_WEBUI_MODULES += ["open_webui.utils.misc", "open_webui.utils.access_control"]
OPEN_WEBUI_MODULES += ["open_webui.utils.access_control.folders"]

USER = {"id": "u1", "name": "Zoë Keller", "email": "zoe.keller@example.com"}
ENGLISH_BROWSER = "en-US,en;q=0.9"
CONFIRMATION_REQUEST = {
    "_event_name": "HumanInTheLoopConfirmationRequestEvent",
    "_parent_event_names": ["HumanInTheLoopRequestEvent"],
    "hitl_type": "confirmation",
    "question": "Darf ich fortfahren?",
    "topic": {
        "event_name": "HumanInTheLoopConfirmationResponseEvent",
        "display_id": "d1",
        "agent_class": "RAGAgent",
        "agent_id": "hr",
    },
}

EXPECTED_LANGUAGE = [
    pytest.param({"variables": {"{{USER_LANGUAGE}}": "de-DE"}}, f"de-DE, {ENGLISH_BROWSER}", id="german chosen"),
    pytest.param({"variables": {"{{USER_LANGUAGE}}": "fr-FR"}}, f"fr-FR, {ENGLISH_BROWSER}", id="french chosen"),
    pytest.param({"variables": {"{{USER_LANGUAGE}}": "it-IT"}}, f"it-IT, {ENGLISH_BROWSER}", id="italian chosen"),
    pytest.param({"variables": {"{{USER_LANGUAGE}}": ""}}, ENGLISH_BROWSER, id="empty language"),
    pytest.param({"variables": {"{{USER_NAME}}": "Zoë"}}, ENGLISH_BROWSER, id="no language among the variables"),
    pytest.param({"variables": None}, ENGLISH_BROWSER, id="null variables"),
    pytest.param({}, ENGLISH_BROWSER, id="no variables"),
]


def _load(monkeypatch: pytest.MonkeyPatch, pipe_file: str) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://s3")
    monkeypatch.setenv("AIHUB_MERGE_MODEL", "merge-model")
    path = FUNCTIONS / pipe_file
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    requests: list[httpx.Request] = []
    real_client = httpx.AsyncClient

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={})
        if request.url.path.endswith("/chat/completions") and not json.loads(request.content)["stream"]:
            return httpx.Response(200, json={"choices": []})
        if request.url.path.endswith("/UserMessageEvent/stream"):
            return httpx.Response(200, text=f"data: {json.dumps(CONFIRMATION_REQUEST)}\n\ndata: [DONE]\n\n")
        return httpx.Response(200, text="data: [DONE]\n\n")

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(answer), **kwargs)
    )
    return requests


def _request(accept_language: str | None = ENGLISH_BROWSER) -> SimpleNamespace:
    return SimpleNamespace(headers={"Accept-Language": accept_language} if accept_language else {})


async def _run(module: Any, metadata: dict[str, Any], request: Any, stream: bool = True) -> None:
    arguments: dict[str, Any] = {
        "body": {
            "model": f"{module.__name__}.RAGAgent.hr",
            "messages": [{"role": "user", "content": "Hallo"}],
            "stream": stream,
        },
        "__user__": USER,
        "__metadata__": {"chat_id": "local:c1", "message_id": "m1", **metadata},
        "__request__": request,
    }
    if module.__name__ == "aihub_pipeline":
        arguments |= {"__event_emitter__": AsyncMock(), "__event_call__": AsyncMock(return_value=True)}
    result = await module.Pipe().pipe(**arguments)
    if hasattr(result, "__aiter__"):
        async for _ in result:
            pass


@pytest.mark.parametrize(("metadata", "expected"), EXPECTED_LANGUAGE)
@pytest.mark.asyncio
async def test_every_call_of_a_turn_and_the_answer_to_its_dialog_names_the_chosen_language(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], metadata: dict[str, Any], expected: str
) -> None:
    await _run(_load(monkeypatch, "aihub_pipeline.py"), metadata, _request())

    assert [request.url.path.split("/")[-2:] for request in sent if request.method == "POST"] == [
        ["UserMessageEvent", "stream"],
        ["HumanInTheLoopConfirmationResponseEvent", "stream"],
    ]
    assert {request.headers.get("Accept-Language") for request in sent} == {expected}


@pytest.mark.parametrize("stream", [True, False], ids=["streaming", "blocking"])
@pytest.mark.parametrize(("metadata", "expected"), EXPECTED_LANGUAGE)
@pytest.mark.asyncio
async def test_a_merge_names_the_chosen_language(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], metadata: dict[str, Any], expected: str, stream: bool
) -> None:
    merge = {"task": "moa_response_generation", **metadata}

    await _run(_load(monkeypatch, "aihub_pipeline.py"), merge, _request(), stream)

    (request,) = sent
    assert request.url.path.endswith("/openai/chat/completions")
    assert request.headers.get("Accept-Language") == expected


@pytest.mark.parametrize("stream", [True, False], ids=["streaming", "blocking"])
@pytest.mark.parametrize(("metadata", "expected"), EXPECTED_LANGUAGE)
@pytest.mark.asyncio
async def test_the_openai_pipe_names_the_chosen_language(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], metadata: dict[str, Any], expected: str, stream: bool
) -> None:
    await _run(_load(monkeypatch, "openai_pipeline.py"), metadata, _request(), stream)

    (request,) = sent
    assert request.headers.get("Accept-Language") == expected


@pytest.mark.parametrize("pipe_file", ["aihub_pipeline.py", "openai_pipeline.py"])
@pytest.mark.asyncio
async def test_no_language_is_named_when_neither_openwebui_nor_the_browser_gives_one(
    monkeypatch: pytest.MonkeyPatch, sent: list[httpx.Request], pipe_file: str
) -> None:
    await _run(_load(monkeypatch, pipe_file), {}, _request(accept_language=None))

    assert sent
    assert all("Accept-Language" not in request.headers for request in sent)
