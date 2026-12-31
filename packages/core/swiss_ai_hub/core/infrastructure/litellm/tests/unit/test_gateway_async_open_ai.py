"""Every retry of a call rejected for a used-up quota costs the user another 30 s of LiteLLM's own retries."""

from collections.abc import AsyncIterator, Iterator
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from llama_index.core.base.llms.types import ChatMessage
from openai import APIStatusError, RateLimitError

from swiss_ai_hub.core.exceptions.model_quota_exhausted_error import ModelQuotaExhaustedError
from swiss_ai_hub.core.generative_ai.resources.models.llm.resilient_open_ai_like import ResilientOpenAILike
from swiss_ai_hub.core.infrastructure.litellm.gateway_async_open_ai import GatewayAsyncOpenAI

pytestmark = pytest.mark.unit

QUOTA_USED_UP = "litellm.RateLimitError: RateLimitError: OpenAIException - maximum_token_reached"
TOO_MANY_PER_MINUTE = "litellm.RateLimitError: RateLimitError: OpenAIException - rate_limit_exceeded"
MESSAGES = [ChatMessage(role="user", content="Hi")]


class _Rejection(httpx.AsyncByteStream):
    """Unread until someone reads it, as a rejection from the network is."""

    def __init__(self, message: str) -> None:
        self._message = message

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield f'{{"error": {{"message": "{self._message}", "code": "429"}}}}'.encode()


class _Gateway:
    def __init__(self, message: str) -> None:
        self.calls = 0
        self._message = message

    async def __call__(self, _transport: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        headers = {"content-type": "application/json"}
        return httpx.Response(429, request=request, headers=headers, stream=_Rejection(self._message))


@pytest.fixture(autouse=True)
def no_waiting_between_retries() -> Iterator[None]:
    with patch("anyio.sleep", AsyncMock()), patch("asyncio.sleep", AsyncMock()):
        yield


def _rejecting_with(message: str, monkeypatch: pytest.MonkeyPatch) -> _Gateway:
    gateway = _Gateway(message)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", lambda *args: gateway(*args))
    return gateway


async def _ask(client: GatewayAsyncOpenAI, stream: bool) -> None:
    await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "Hi"}], stream=stream)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_a_used_up_quota_is_not_retried(stream: bool, monkeypatch: pytest.MonkeyPatch):
    gateway = _rejecting_with(QUOTA_USED_UP, monkeypatch)

    with pytest.raises(ModelQuotaExhaustedError):
        await _ask(GatewayAsyncOpenAI(api_key="k", base_url="http://litellm", max_retries=3), stream)

    assert gateway.calls == 1


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_a_limit_per_minute_is_still_retried(stream: bool, monkeypatch: pytest.MonkeyPatch):
    gateway = _rejecting_with(TOO_MANY_PER_MINUTE, monkeypatch)

    with pytest.raises(RateLimitError):
        await _ask(GatewayAsyncOpenAI(api_key="k", base_url="http://litellm", max_retries=3), stream)

    assert gateway.calls == 4


@pytest.mark.asyncio
async def test_a_users_copy_of_the_shared_client_does_not_retry_either(monkeypatch: pytest.MonkeyPatch):
    gateway = _rejecting_with(QUOTA_USED_UP, monkeypatch)
    users_copy = GatewayAsyncOpenAI(api_key="k", base_url="http://litellm").with_options(api_key="user")

    with pytest.raises(ModelQuotaExhaustedError):
        await _ask(users_copy, stream=False)

    assert gateway.calls == 1


async def _chat(llm: ResilientOpenAILike, stream: bool) -> None:
    if stream:
        async for _ in await llm.astream_chat(MESSAGES):
            pass
    else:
        await llm.achat(MESSAGES)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.asyncio
async def test_an_agents_model_call_fails_on_the_first_rejection(stream: bool, monkeypatch: pytest.MonkeyPatch):
    gateway = _rejecting_with(QUOTA_USED_UP, monkeypatch)
    llm = ResilientOpenAILike(
        model="m", api_base="http://litellm", api_key="k", is_chat_model=True, timeout=300.0, connect_timeout=5.0
    )

    with pytest.raises(APIStatusError):
        await _chat(llm, stream)
    await llm.aclose()

    assert gateway.calls == 1
