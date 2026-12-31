"""A run whose model is overloaded ends with a sentence for the user, in the language of the chat."""

from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from openai import APIStatusError
from swiss_ai_hub.core.events.agent import ExceptionEvent

from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.dispatchers.agent_dispatcher import AgentDispatcher


def _error(status: int, message: str) -> APIStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "http://litellm/chat/completions"))
    return APIStatusError(message, response=response, body={"message": message})


async def _event(error: Exception, locale: str) -> ExceptionEvent:
    run_context = Mock(spec=RunContext, get=AsyncMock(return_value=locale))
    return await AgentDispatcher._step_failure_event(error, "the cause in the log", run_context)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "message"),
    [
        ("en", "The AI model is overloaded right now. Please try again later."),
        ("de", "Das KI-Modell ist gerade überlastet. Bitte versuchen Sie es später noch einmal."),
    ],
)
async def test_an_overloaded_model_is_reported_in_the_language_of_the_chat(locale: str, message: str) -> None:
    event = await _event(_error(429, "maximum_token_reached"), locale)

    assert (event.message, event.http_status_code) == (message, 503)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_error(400, "Invalid model name"), ValueError("a step's own bug")])
async def test_any_other_failure_keeps_its_cause(error: Exception) -> None:
    event = await _event(error, "en")

    assert (event.message, event.http_status_code) == ("the cause in the log", 500)
