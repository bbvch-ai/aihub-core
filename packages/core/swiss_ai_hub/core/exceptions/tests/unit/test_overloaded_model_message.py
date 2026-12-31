import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openai import APIStatusError
from starlette.requests import Request

from swiss_ai_hub.core.exceptions.model_gateway_error_handler import ModelGatewayErrorHandler
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler

pytestmark = pytest.mark.unit

QUOTA_USED_UP = (
    "litellm.RateLimitError: RateLimitError: OpenAIException - maximum_token_reached\n\n"
    "LiteLLM: model group 'text-generation/Kimi-K2.6' failed with the error above. No fallback was attempted."
)
SPENDING_LIMIT = "Budget has been exceeded! Current cost: 10.2, Max budget: 10.0"
MESSAGES = {
    "en": "The AI model is overloaded right now. Please try again later.",
    "de": "Das KI-Modell ist gerade überlastet. Bitte versuchen Sie es später noch einmal.",
    "fr": "Le modèle d'IA est surchargé en ce moment. Veuillez réessayer plus tard.",
    "it": "Il modello di IA è sovraccarico in questo momento. Riprova più tardi.",
}


def _error(status: int, message: str) -> APIStatusError:
    body = {"message": message, "type": "throttling_error", "param": None, "code": str(status)}
    response = httpx.Response(status, request=httpx.Request("POST", "http://litellm:4000/chat/completions"), json=body)
    return APIStatusError(f"Error code: {status} - {{'error': {body}}}", response=response, body=body)


@pytest.mark.parametrize("locale", MESSAGES)
@pytest.mark.parametrize("status", [429, 529])
def test_an_overloaded_model_is_named_in_the_users_language(status: int, locale: str):
    message = ModelGatewayErrorHandler.user_message(_error(status, QUOTA_USED_UP), LocaleHandler(locale))

    assert message == MESSAGES[locale]


@pytest.mark.parametrize(
    "error",
    [
        _error(429, SPENDING_LIMIT),
        _error(429, "ExceededBudget: User=u1 over budget. Spend=10.2, Budget=10.0"),
        _error(429, "LiteLLM Team: t1, exceeded budget for model=text-generation/some-model"),
        _error(429, "Session budget exceeded for session s1."),
        _error(503, "Service Unavailable"),
        _error(400, "Invalid model name"),
        ValueError("a step's own bug"),
    ],
)
def test_a_failure_that_waiting_does_not_solve_keeps_its_own_message(error: Exception):
    message = ModelGatewayErrorHandler.user_message(error, LocaleHandler("en"))

    assert message == ModelGatewayErrorHandler.cause_of(error)


def test_the_log_still_names_the_cause():
    assert "maximum_token_reached" in ModelGatewayErrorHandler.cause_of(_error(429, QUOTA_USED_UP))


@pytest.mark.parametrize("locale", MESSAGES)
@pytest.mark.asyncio
async def test_the_response_to_a_plain_model_chat_speaks_the_requests_language(locale: str):
    app = FastAPI()
    ModelGatewayErrorHandler.register(app)

    @app.get("/chat")
    async def chat(request: Request) -> None:
        request.state.locale = locale
        raise _error(429, QUOTA_USED_UP)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/chat")

    assert (response.status_code, response.json()["error"]["message"]) == (429, MESSAGES[locale])


def test_a_model_with_budget_in_its_name_can_still_be_overloaded():
    error = _error(429, "Rate limited. Received Model Group=text-generation/budget-model")

    assert ModelGatewayErrorHandler.is_overloaded(error)
