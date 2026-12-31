from typing import Any, override

import httpx
from openai import APIStatusError, AsyncOpenAI, DefaultAsyncHttpxClient

from swiss_ai_hub.core.exceptions.model_quota_exhausted_error import ModelQuotaExhaustedError


class GatewayAsyncOpenAI(AsyncOpenAI):
    """The OpenAI client for LiteLLM: it gives up at once when the provider's quota is used up.

    LiteLLM already retries a rejected call for about 30 s. The SDK repeated all of that for every retry of its own, so
    a chat waited minutes for an error that was certain from the first answer. Other rate limits are retried as before:
    a limit per minute does pass, and extracting from many documents relies on waiting for it.
    """

    def __init__(self, *, http_client: httpx.AsyncClient | None = None, **kwargs: Any) -> None:
        # `with_options` passes the copied client's own http client, which has the hook already.
        super().__init__(
            http_client=http_client
            or DefaultAsyncHttpxClient(event_hooks={"response": [self._stop_retries_on_exhausted_quota]}),
            **kwargs,
        )

    @staticmethod
    async def _stop_retries_on_exhausted_quota(response: httpx.Response) -> None:
        """A hook, because the SDK decides about a retry before it has read the body of a streamed call's rejection."""
        if response.status_code != ModelQuotaExhaustedError.STATUS_CODE:
            return
        await response.aread()
        if ModelQuotaExhaustedError.matches(response.status_code, response.text):
            response.headers["x-should-retry"] = "false"

    @override
    def _make_status_error(self, err_msg: str, *, body: object, response: httpx.Response) -> APIStatusError:
        error = super()._make_status_error(err_msg, body=body, response=response)
        if ModelQuotaExhaustedError.matches(response.status_code, response.text):
            return ModelQuotaExhaustedError(err_msg, response=response, body=error.body)
        return error
