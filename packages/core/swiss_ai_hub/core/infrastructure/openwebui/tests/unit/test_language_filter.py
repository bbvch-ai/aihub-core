"""Plain model chats reach the API through OpenWebUI's own OpenAI connection, which forwards no language.

The filter puts the user's language into the request body instead, and only for models our API serves: any other
connection an admin adds may refuse a field it does not know. OpenWebUI's own modules only exist inside its container,
so they are stubbed to load the filter from its file path.
"""

import filecmp
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from swiss_ai_hub.core.infrastructure.openwebui.openwebui_provisioner import AIHUB_MANAGED_META_KEY

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[8]
GENERATED_FILTER = REPO_ROOT / "infra/configs/openwebui/functions/aihub_language_filter.py"
TEMPLATE_FILTER = REPO_ROOT / "infra/deployment/templates/openwebui_functions/aihub_language_filter.py"
OPEN_WEBUI_MODULES = ["open_webui", "open_webui.models", "open_webui.models.models"]

MANAGED_MODEL = "text-generation/Kimi-K2.6"
AGENT_MODEL = "aihub-pipeline.RAGAgent.my-profile"
FOREIGN_MODEL = "gpt-from-another-connection"
FRENCH = {"variables": {"{{USER_LANGUAGE}}": "fr-FR"}}


def _row(base_model_id: str | None = None, **meta: Any) -> SimpleNamespace:
    return SimpleNamespace(base_model_id=base_model_id, meta=SimpleNamespace(model_dump=lambda: meta))


ROWS = {
    MANAGED_MODEL: _row(**{AIHUB_MANAGED_META_KEY: True}),
    AGENT_MODEL: _row(**{AIHUB_MANAGED_META_KEY: True}),
    FOREIGN_MODEL: _row(description="added by an admin"),
    "my-assistant": _row(base_model_id=MANAGED_MODEL),
    "my-foreign-assistant": _row(base_model_id=FOREIGN_MODEL),
}


@pytest.fixture
def language_filter(monkeypatch: pytest.MonkeyPatch) -> Any:
    for name in OPEN_WEBUI_MODULES:
        monkeypatch.setitem(sys.modules, name, MagicMock())
    sys.modules["open_webui.models.models"].Models.get_model_by_id = AsyncMock(side_effect=ROWS.get)
    spec = importlib.util.spec_from_file_location("aihub_language_filter", GENERATED_FILTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Filter()


def _browser(accept_language: str | None) -> SimpleNamespace:
    return SimpleNamespace(headers={"Accept-Language": accept_language} if accept_language else {})


@pytest.mark.asyncio
@pytest.mark.parametrize("model", [MANAGED_MODEL, "my-assistant"])
async def test_our_models_get_the_chosen_language_before_the_browsers(language_filter: Any, model: str) -> None:
    body = await language_filter.inlet({"model": model}, __metadata__=FRENCH, __request__=_browser("en-US,en;q=0.9"))

    assert body == {"model": model, "locale": "fr-FR, en-US,en;q=0.9"}


@pytest.mark.asyncio
@pytest.mark.parametrize("model", [FOREIGN_MODEL, "my-foreign-assistant", AGENT_MODEL, "unregistered"])
async def test_other_models_get_no_extra_field(language_filter: Any, model: str) -> None:
    body = await language_filter.inlet({"model": model}, __metadata__=FRENCH, __request__=_browser("en-US"))

    assert body == {"model": model}


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [None, {}, {"variables": None}, {"variables": {}}])
async def test_the_browsers_language_applies_when_none_was_chosen(language_filter: Any, metadata: Any) -> None:
    body = await language_filter.inlet({"model": MANAGED_MODEL}, __metadata__=metadata, __request__=_browser("it-IT"))

    assert body["locale"] == "it-IT"


@pytest.mark.asyncio
async def test_a_request_without_any_language_is_left_alone(language_filter: Any) -> None:
    body = await language_filter.inlet({"model": MANAGED_MODEL}, __metadata__={}, __request__=_browser(None))

    assert body == {"model": MANAGED_MODEL}


def test_the_generated_filter_matches_its_template() -> None:
    assert filecmp.cmp(GENERATED_FILTER, TEMPLATE_FILTER, shallow=False)
