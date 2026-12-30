"""The step labels above an answer: in the language the turn is answered in, like the notices and the answer itself.

Every display event names its step in all our languages, so the pipe picks one. It imports Open WebUI's own modules,
which only exist inside that container, so they are stubbed to load it.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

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

LABELS = {"de": "Schritt", "en": "Step", "fr": "Étape", "it": "Passo"}
MEMORY = {"id": "m1", "memory": "Likes tea"}
STEP_EVENTS = [
    pytest.param({"_event_name": "SomeEvent", "_parent_event_names": ["DisplayEvent"]}, id="any step"),
    pytest.param({"_parent_event_names": ["RetrieverEvent"], "nodes": [{"id": "n1"}]}, id="documents found"),
    pytest.param({"_event_name": "FetchWebPagesEvent", "urls": ["https://example.com"]}, id="reading web pages"),
    pytest.param({"_parent_event_names": ["RetrieveUserMemoryEvent"], "memories": [MEMORY]}, id="user memories"),
    pytest.param(
        {"_parent_event_names": ["RetrieveOrganizationMemoryEvent"], "memories": [MEMORY]}, id="organization memories"
    ),
]


@pytest.fixture
def pipe(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    monkeypatch.setenv("S3_ENDPOINT_URL", "http://s3")
    spec = importlib.util.spec_from_file_location("aihub_pipeline", PIPE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _labels(pipe: Any, event: dict[str, Any], accept_language: str | None) -> list[str]:
    emitter = AsyncMock()
    context = pipe.EventContext(
        state_manager=pipe.StreamingStateManager(),
        emitter=emitter,
        caller=MagicMock(),
        headers={"Accept-Language": accept_language} if accept_language else {},
        agent_class="RAGAgent",
        agent_id="hr",
        thread_id="t1",
        stream_service=MagicMock(),
    )
    await pipe.EventProcessorFactory.create_chain().process(event, context)
    sent = [call.args[0] for call in emitter.await_args_list]
    return [event["data"]["description"] for event in sent if event["type"] == "status"]


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("event", STEP_EVENTS)
@pytest.mark.asyncio
async def test_a_step_is_named_in_the_language_of_the_turn(pipe: Any, event: dict[str, Any], locale: str) -> None:
    labels = await _labels(pipe, {**event, "display_description": LABELS}, f"{locale}-CH, en-US,en;q=0.9")

    assert labels == [LABELS[locale]]


@pytest.mark.parametrize("german", [{}, {"de": None}], ids=["missing", "null"])
@pytest.mark.asyncio
async def test_a_step_without_a_text_in_that_language_is_named_in_english(pipe: Any, german: dict[str, None]) -> None:
    event = {"_parent_event_names": ["DisplayEvent"], "display_description": {**german, "en": "Step"}}

    assert await _labels(pipe, event, "de-DE") == ["Step"]


@pytest.mark.parametrize("description", [{}, {"display_description": None}], ids=["missing", "null"])
@pytest.mark.asyncio
async def test_a_step_without_any_text_still_shows_progress(pipe: Any, description: dict[str, None]) -> None:
    assert await _labels(pipe, {"_parent_event_names": ["DisplayEvent"], **description}, "de-DE") == ["Processing..."]


@pytest.mark.parametrize(
    ("accept_language", "expected"),
    [
        ("de-DE, en-US", ["2 Webseiten gelesen", "Nicht gelesen: https://example.com/{gone}"]),
        ("en-US", ["Read 2 web pages", "Could not read: https://example.com/{gone}"]),
        ("fr-FR", ["2 pages web lues", "Pages non lues : https://example.com/{gone}"]),
        ("it-IT", ["2 pagine web lette", "Pagine non lette: https://example.com/{gone}"]),
    ],
)
@pytest.mark.asyncio
async def test_the_pages_read_and_not_read_are_reported_in_the_language_of_the_turn(
    pipe: Any, accept_language: str, expected: list[str]
) -> None:
    event = {
        "_event_name": "WebPagesFetchedEvent",
        "grounding_nodes": [{"id": "p1", "source": "https://a.example"}, {"id": "p2", "source": "https://b.example"}],
        "failures": [{"url": "https://example.com/{gone}", "reason": "not_found"}],
    }

    assert await _labels(pipe, event, accept_language) == expected


@pytest.mark.asyncio
async def test_a_single_page_is_not_reported_as_several(pipe: Any) -> None:
    event = {"_event_name": "WebPagesFetchedEvent", "grounding_nodes": [{"id": "p1", "source": "https://a.example"}]}

    assert await _labels(pipe, event, "de-DE") == ["1 Webseite gelesen"]
