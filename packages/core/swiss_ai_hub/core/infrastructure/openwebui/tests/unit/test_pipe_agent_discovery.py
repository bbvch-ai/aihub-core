"""Which agents the pipe offers in OpenWebUI's model picker: the API lists them a page at a time (#110)."""

import importlib.util
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
TEMPLATE_PIPE = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_pipeline.py"
GENERATED_PIPE = REPO_ROOT / "infra/configs/openwebui/functions/aihub_pipeline.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.chats", "open_webui.models.files"]
OPEN_WEBUI_MODULES += ["open_webui.models.users", "open_webui.utils", "open_webui.utils.chat_id"]
OPEN_WEBUI_MODULES += ["open_webui.models.notes", "open_webui.models.access_grants", "open_webui.models.folders"]
OPEN_WEBUI_MODULES += ["open_webui.utils.misc", "open_webui.utils.access_control"]
OPEN_WEBUI_MODULES += ["open_webui.utils.access_control.folders"]


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    spec = importlib.util.spec_from_file_location("aihub_pipeline", TEMPLATE_PIPE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _agent(agent_id: str, *, conversational: bool = True, online: bool = True) -> dict[str, Any]:
    return {
        "agent_class": "Chat",
        "agent_id": agent_id,
        "agent_config": {"name": f"{agent_id} name"},
        "is_conversational": conversational,
        "is_online": online,
    }


def _api_answering(monkeypatch: pytest.MonkeyPatch, answer: Any) -> list[httpx.Request]:
    requests: list[httpx.Request] = []

    def recorded(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return answer(request)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kwargs: real_client(transport=httpx.MockTransport(recorded), **kwargs)
    )
    return requests


def _paged(pages: list[list[dict[str, Any]]]) -> Any:
    def answer(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(200, json={"instances": pages[page - 1], "total_pages": len(pages)})

    return answer


async def _discover(pipe: Any) -> list[dict[str, str]]:
    return await pipe.AgentDiscoveryService("http://api", "api-key", "", 30, "en").discover_agents()


@pytest.mark.asyncio
async def test_every_page_of_online_agents_is_read(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _api_answering(monkeypatch, _paged([[_agent("a"), _agent("b")], [_agent("c")]]))

    agents = await _discover(pipe)

    assert [agent["id"] for agent in agents] == ["Chat.a", "Chat.b", "Chat.c"]
    assert agents[0]["name"] == "a name"
    assert [dict(request.url.params) for request in requests] == [
        {"online": "true", "page": "1", "page_size": "100"},
        {"online": "true", "page": "2", "page_size": "100"},
    ]


@pytest.mark.asyncio
async def test_only_conversational_agents_are_offered(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _api_answering(monkeypatch, _paged([[_agent("chat"), _agent("batch", conversational=False)]]))

    assert [agent["id"] for agent in await _discover(pipe)] == ["Chat.chat"]


@pytest.mark.asyncio
async def test_no_agents_reads_one_page_and_says_so(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _api_answering(
        monkeypatch, lambda request: httpx.Response(200, json={"instances": [], "total_pages": 0})
    )

    assert await _discover(pipe) == [{"id": "error", "name": "No online conversational agents available"}]
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_an_api_from_before_the_paginated_list_still_works(pipe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Updating the pipe before the API must not empty the picker."""
    _api_answering(monkeypatch, lambda request: httpx.Response(200, json=[_agent("a"), _agent("b", online=False)]))

    assert [agent["id"] for agent in await _discover(pipe)] == ["Chat.a"]


def test_the_deployed_copy_matches_the_template() -> None:
    assert GENERATED_PIPE.read_text(encoding="utf-8") == TEMPLATE_PIPE.read_text(encoding="utf-8")
