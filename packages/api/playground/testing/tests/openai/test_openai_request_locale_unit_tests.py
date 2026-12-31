"""OpenWebUI's own OpenAI connection sends no language header, so a plain model chat names its language in the body."""

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import openai
import pytest
from fastapi.routing import APIRoute
from swiss_ai_hub.core.testing.auth_utils import TestAuthHandler
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.routes.openai.dto.chat_completion_request import ChatCompletionRequest
from swiss_ai_hub.api.routes.openai.openai_controller import OpenaiController
from swiss_ai_hub.api.routes.openai.openai_service import OpenaiService

_SERVICE = "swiss_ai_hub.api.routes.openai.openai_service"
_MODEL = "text-generation/Kimi-K2.6"
_IDENTITY_KEY = "lib.prompt.model.identity_system_message"


async def _sent_to_the_gateway(with_assistants: bool, **fields: Any) -> dict[str, Any]:
    """The arguments of the LiteLLM call for a request whose headers resolved to German."""
    request = ChatCompletionRequest(model=_MODEL, messages=[{"role": "user", "content": "hi"}], **fields)
    client = openai.AsyncOpenAI(api_key="test", base_url="http://gateway.test")
    create = AsyncMock(return_value=SimpleNamespace(choices=[]))
    controller = OpenaiController(auth=TestAuthHandler())
    controller = controller.chat_completion_with_assistants() if with_assistants else controller.chat_completion()
    endpoint = next(route.endpoint for route in controller.router.routes if isinstance(route, APIRoute))
    arguments: dict[str, Any] = {
        "completion_request": request,
        "request": SimpleNamespace(headers={}, state=SimpleNamespace()),
        "user": fake_user(),
        "t": ApiLocaleHandler(locale="de"),
        "s3_client": Mock(),
    }
    if with_assistants:
        arguments |= {name: Mock() for name in ("nc", "usage_limits", "external_agent_event_distributor")}
    with (
        patch.object(OpenaiService, "get_model", AsyncMock()),
        patch.object(OpenaiService, "_assert_model_access", AsyncMock()),
        patch.object(OpenaiService, "_max_output_tokens", AsyncMock(return_value=None)),
        patch.object(OpenaiService, "_create_completion", create),
        patch(f"{_SERVICE}.LiteLLMService.openai_aclient_for_user", AsyncMock(return_value=client)),
    ):
        await endpoint(**arguments)
    assert arguments["request"].state.locale == request.localized(arguments["t"]).locale
    return create.await_args.args[1]


def _identity(locale: str) -> str:
    return ApiLocaleHandler(locale=locale)(_IDENTITY_KEY).format(model_name="Kimi-K2.6")


@pytest.mark.asyncio
@pytest.mark.parametrize("with_assistants", [False, True])
@pytest.mark.parametrize(
    ("fields", "expected"),
    [({"locale": "fr-FR, en-US"}, "fr"), ({"locale": "it"}, "it"), ({"locale": None}, "de"), ({}, "de")],
)
async def test_the_identity_prompt_follows_the_language_in_the_body(
    with_assistants: bool, fields: dict[str, Any], expected: str
) -> None:
    sent = await _sent_to_the_gateway(with_assistants, **fields)

    assert sent["messages"][0] == {"role": "system", "content": _identity(expected)}


@pytest.mark.asyncio
async def test_the_field_is_not_forwarded_to_the_model_provider() -> None:
    sent = await _sent_to_the_gateway(False, locale="fr-FR")

    assert "locale" not in sent
    assert "locale" not in sent["extra_body"]


@pytest.mark.parametrize(
    ("locale", "expected"), [("fr", "fr"), ("es-ES, en-US", "en"), ("en-US,en;q=0.9", "en"), (None, "it")]
)
def test_error_texts_use_the_language_in_the_body(locale: str | None, expected: str) -> None:
    request = ChatCompletionRequest(model=_MODEL, messages=[], locale=locale)

    assert request.localized(ApiLocaleHandler(locale="it")).locale == expected
