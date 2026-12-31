import asyncio
import weakref
from collections.abc import Callable
from typing import Annotated, Any, ClassVar

import httpx
import openai
from pydantic import Field, SecretStr

from swiss_ai_hub.core.infrastructure.litellm.gateway_async_open_ai import GatewayAsyncOpenAI
from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings


class LiteLLMProxySettings(EnvironmentSettings):
    model_config = EnvironmentSettings.create_settings_config("LITE_LLM_PROXY_")

    _sync_clients: ClassVar[dict[str, httpx.Client]] = {}
    _async_clients: ClassVar[weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, Any]]] = (
        weakref.WeakKeyDictionary()
    )

    BASE_URL: Annotated[str, Field(description="The base URL of the model.")]
    API_KEY: Annotated[
        SecretStr | None,
        Field(
            description="The LiteLLM master key. Each user's LiteLLM key is derived from it, so a new master key "
            "gives every user a new key; the keys derived from the old one stay valid until they are removed in "
            "LiteLLM."
        ),
    ] = None

    INTERNAL_BASE_URL: Annotated[
        str | None,
        Field(
            description="In-cluster LiteLLM URL that Langfuse dials from its own containers when running managed "
            "evaluators. Falls back to BASE_URL, which is already correct wherever the API and Langfuse share a "
            "network; set it only where they do not, as in local development where the API runs on the host. Its "
            "hostname must appear in LANGFUSE_LLM_CONNECTION_WHITELISTED_HOST on langfuse-web and langfuse-worker."
        ),
    ] = None

    CONNECT_TIMEOUT_SECONDS: Annotated[
        float,
        Field(
            gt=0,
            description="How long an LLM or embedding call may take to open its connection to the gateway. Kept "
            "far below the request timeout: a connect that never completes has nothing in flight, so failing it "
            "in seconds lets the SDK retry at once instead of waiting out the whole request timeout.",
        ),
    ] = 5.0

    USER_MAX_BUDGET: Annotated[
        float | None,
        Field(description="Budget available to a user in one period. A change reaches existing users too."),
    ] = None
    USER_SOFT_BUDGET: Annotated[
        float | None,
        Field(
            description="Get alerts when user crosses given budget, doesn't block requests. Applies to users created "
            "after it is set: LiteLLM cannot change it on an existing user."
        ),
    ] = None
    USER_MAX_PARALLEL_REQUESTS: Annotated[
        int | None,
        Field(
            description="Rate limit a user based on the number of parallel requests. "
            "Raises 429 error, if user's parallel requests > x. Applies to users created after it is set: LiteLLM "
            "cannot remove it from an existing user."
        ),
    ] = None
    USER_TPM_LIMIT: Annotated[
        int | None,
        Field(
            description="Specify tpm limit for a given user (Tokens per minute). A change reaches existing users too."
        ),
    ] = None
    USER_RPM_LIMIT: Annotated[
        int | None,
        Field(
            description="Specify rpm limit for a given user (Requests per minute). A change reaches existing users too."
        ),
    ] = None
    USER_BUDGET_DURATION: Annotated[
        str | None,
        Field(
            description="Budget is reset at the end of specified duration. If not set, budget is never reset. "
            'You can set duration as seconds ("30s"), minutes ("30m"), hours ("30h"), days ("30d"), '
            'months ("1mo"). A change reaches existing users too, and starts their budget period anew.'
        ),
    ] = None

    USER_RECONCILE_INTERVAL_SECONDS: Annotated[
        float,
        Field(
            gt=0,
            description="How often the API brings LiteLLM's users in line with Keycloak: it pushes changed limits, "
            "blocks the keys of disabled users and deletes users removed from Keycloak. Runs once per interval "
            "across all API replicas.",
        ),
    ] = 300.0
    USER_RECONCILE_EXEMPT_USER_IDS: Annotated[
        str,
        Field(
            description="Comma-separated LiteLLM user ids the reconciliation leaves alone although Keycloak has no "
            "such user. Development sets the test identity here, whose key test processes cache for hours.",
        ),
    ] = ""

    def get_internal_base_url(self) -> str:
        """Langfuse dials the registered connection itself, from a container that may not share BASE_URL's vantage."""
        return self.INTERNAL_BASE_URL or self.BASE_URL

    @property
    def authorization_header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.API_KEY.get_secret_value()}"}

    @property
    def user_ids_exempt_from_reconciliation(self) -> set[str]:
        return {user_id.strip() for user_id in self.USER_RECONCILE_EXEMPT_USER_IDS.split(",") if user_id.strip()}

    @staticmethod
    def client_is_closed(client: Any) -> bool:
        """`httpx` exposes `is_closed` as a property, the OpenAI SDK as a method — reading it raw is truthy."""
        is_closed = client.is_closed
        return is_closed() if callable(is_closed) else is_closed

    @staticmethod
    def pooled_async_client[TClient](key: str, create: Callable[[], TClient]) -> TClient:
        """
        Return the process-wide client for `key`, creating it on first use.

        Keyed by event loop as well: a client's pooled connections belong to the loop that opened them, so
        one cached from another loop fails on reuse. The weak keys let a finished loop drop its clients.

        A closed client is replaced rather than handed out: `aclose_pooled_clients` drops its entries before
        closing them, but nothing stops a caller from closing one directly, and a poisoned entry would
        otherwise fail every later access for the process lifetime.
        """
        loop_clients = LiteLLMProxySettings._async_clients.setdefault(asyncio.get_running_loop(), {})
        if key not in loop_clients or LiteLLMProxySettings.client_is_closed(loop_clients[key]):
            loop_clients[key] = create()
        return loop_clients[key]

    @classmethod
    async def aclose_pooled_clients(cls) -> None:
        """
        Close the clients pooled for the running loop, plus the process-wide sync client.

        Dropping them from the pools lets a later access rebuild them: a process that starts a second app on
        the same loop — the API test runners do — must not inherit closed clients.
        """
        for client in cls._async_clients.pop(asyncio.get_running_loop(), {}).values():
            if isinstance(client, httpx.AsyncClient):
                await client.aclose()
            else:
                await client.close()

        for sync_client in cls._sync_clients.values():
            sync_client.close()
        cls._sync_clients.clear()

    @property
    def httpx_client(self) -> httpx.Client:
        """
        Shared, and callers must not close it.

        A client owns a connection pool, so minting one per access throws away keep-alive and — since httpx
        clients have no finaliser — leaks the pool unless every caller closes it. A closed client is
        replaced rather than handed out, for the reason given on `pooled_async_client`.
        """
        pooled_client = LiteLLMProxySettings._sync_clients.get(self.BASE_URL)
        if pooled_client is None or pooled_client.is_closed:
            LiteLLMProxySettings._sync_clients[self.BASE_URL] = httpx.Client(
                headers=self.authorization_header,
                base_url=self.BASE_URL,
            )
        return LiteLLMProxySettings._sync_clients[self.BASE_URL]

    @property
    def httpx_aclient(self) -> httpx.AsyncClient:
        """Shared, and callers must not close it — see `httpx_client`."""
        return LiteLLMProxySettings.pooled_async_client(
            f"httpx:{self.BASE_URL}",
            lambda: httpx.AsyncClient(headers=self.authorization_header, base_url=self.BASE_URL),
        )

    @property
    def openai_aclient(self) -> openai.AsyncClient:
        """Shared, and callers must not close it — see `httpx_client`."""
        return LiteLLMProxySettings.pooled_async_client(
            f"openai:{self.BASE_URL}",
            lambda: GatewayAsyncOpenAI(api_key=self.API_KEY.get_secret_value(), base_url=self.BASE_URL),
        )
