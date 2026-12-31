import logging
import traceback
from urllib.parse import urlsplit, urlunsplit

from aiohttp import (
    TraceRequestEndParams,
    TraceRequestExceptionParams,
    TraceRequestStartParams,
)
from fastapi import status
from openinference.instrumentation.llama_index import LlamaIndexInstrumentor
from opentelemetry.instrumentation.aiohttp_client import AioHttpClientInstrumentor
from opentelemetry.instrumentation.asyncio import AsyncioInstrumentor
from opentelemetry.instrumentation.botocore import BotocoreInstrumentor
from opentelemetry.instrumentation.httpx import (
    HTTPXClientInstrumentor,
    RequestInfo,
    ResponseInfo,
)
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.instrumentation.jinja2 import Jinja2Instrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.instrumentation.milvus import MilvusInstrumentor
from opentelemetry.instrumentation.pymongo import PymongoInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.semconv.trace import SpanAttributes
from opentelemetry.trace import Span, StatusCode
from redis.asyncio import Redis
from requests import PreparedRequest, Response

logger = logging.getLogger(__name__)


class CustomSpanAttributes(SpanAttributes):
    DB_INSTANCE = "db.instance"
    DB_TYPE = "db.type"
    DB_IP = "db.ip"
    DB_PORT = "db.port"
    ERROR_KIND = "error.kind"
    ERROR_OBJECT = "error.object"
    ERROR_MESSAGE = "error.message"
    RESULT_CODE = "result.code"
    RESULT_MESSAGE = "result.message"
    RESULT_ERRORS = "result.errors"


def _url_without_query(url: str) -> str:
    """Query strings can carry credentials, and span names and URLs are read by everyone with access to the traces."""
    return urlunsplit(urlsplit(url)._replace(query="", fragment=""))


def _client_span_name(method: str, url: str) -> str:
    """
    Method and host only: span names become metric labels in the trace store, and a path carries user, group and
    document ids, so one name per URL grows without bound. The full URL stays in the `http.url` attribute.
    """
    return f"{method} {urlsplit(url).netloc}"


def requests_hook(span: Span, request: PreparedRequest):
    url = _url_without_query(request.url)
    span.update_name(_client_span_name(request.method, url))
    span.set_attributes(
        attributes={
            CustomSpanAttributes.HTTP_URL: url,
            CustomSpanAttributes.HTTP_METHOD: request.method,
        }
    )


def response_hook(span: Span, request: PreparedRequest, response: Response):
    span.set_attributes(
        attributes={
            CustomSpanAttributes.HTTP_STATUS_CODE: response.status_code,
        }
    )
    span.set_status(StatusCode.ERROR if response.status_code >= 400 else StatusCode.OK)


def redis_request_hook(span: Span, instance: Redis, args: tuple, kwargs: dict):
    """Command and key only: the values are run state, such as chat content and the user's forwarded token."""
    try:
        connection_kwargs: dict = instance.connection_pool.connection_kwargs
        host = connection_kwargs.get("host")
        port = connection_kwargs.get("port")
        db = connection_kwargs.get("db")
        span.set_attributes(
            {
                CustomSpanAttributes.DB_INSTANCE: f"{host}/{db}",
                CustomSpanAttributes.DB_NAME: f"{host}/{db}",
                CustomSpanAttributes.DB_TYPE: "redis",
                CustomSpanAttributes.DB_PORT: port,
                CustomSpanAttributes.DB_IP: host,
                CustomSpanAttributes.DB_STATEMENT: " ".join(str(part) for part in args[:2]),
                CustomSpanAttributes.DB_OPERATION: str(args[0]),
            }
        )
    except Exception:  # pylint: disable=W0718
        logger.exception(traceback.format_exc())


def httpx_request_hook(span: Span, request: RequestInfo):
    url = _url_without_query(str(request.url))
    span.update_name(_client_span_name(request.method.decode(), url))
    span.set_attributes(
        attributes={
            CustomSpanAttributes.HTTP_URL: url,
            CustomSpanAttributes.HTTP_METHOD: request.method.decode(),
        }
    )


def httpx_response_hook(span: Span, request: RequestInfo, response: ResponseInfo):
    span.set_attribute(CustomSpanAttributes.HTTP_STATUS_CODE, response.status_code)
    span.set_status(StatusCode.ERROR if response.status_code >= status.HTTP_400_BAD_REQUEST else StatusCode.OK)


# The two hooks below must remain `async def` even though their bodies do no
# async work: OpenTelemetry's httpx instrumentor calls `iscoroutinefunction()`
# on these and silently drops them if they aren't coroutine functions, which
# would disable httpx async telemetry. The underlying work (setting span
# attributes) is pure-CPU so there's nothing to await.
async def httpx_async_request_hook(span: Span, request: RequestInfo):  # noqa: S7503
    httpx_request_hook(span, request)


async def httpx_async_response_hook(span: Span, request: RequestInfo, response: ResponseInfo):  # noqa: S7503
    httpx_response_hook(span, request, response)


def aiohttp_request_hook(span: Span, request: TraceRequestStartParams):
    url = _url_without_query(str(request.url))
    span.update_name(_client_span_name(request.method, url))
    span.set_attributes(
        attributes={
            CustomSpanAttributes.HTTP_URL: url,
            CustomSpanAttributes.HTTP_METHOD: request.method,
        }
    )


def aiohttp_response_hook(span: Span, response: TraceRequestExceptionParams | TraceRequestEndParams):
    if isinstance(response, TraceRequestEndParams):
        span.set_attribute(CustomSpanAttributes.HTTP_STATUS_CODE, response.response.status)
        span.set_status(StatusCode.ERROR if response.response.status >= status.HTTP_400_BAD_REQUEST else StatusCode.OK)
    elif isinstance(response, TraceRequestExceptionParams):
        span.set_status(StatusCode.ERROR)
        span.set_attribute(CustomSpanAttributes.ERROR_MESSAGE, str(response.exception))


class AihubInstrumentor(BaseInstrumentor):
    """
    Custom instrumentor for the application that instruments all required libraries.
    Follows the OpenTelemetry BaseInstrumentor pattern for proper lifecycle management.
    """

    def instrumentation_dependencies(self) -> list[str]:
        """
        Return a list of instrumentation dependencies.
        This can be used to ensure certain packages are installed.
        """
        return []

    def _instrument(self, **kwargs):
        """
        Instrument all the libraries used by the application.
        This method is idempotent - calling it multiple times has no effect.
        """
        logger.info("🔍 Starting application instrumentation...")

        from swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings import OpenTelemetrySettings

        otel_settings = OpenTelemetrySettings()

        if not otel_settings.ENABLED:
            logger.info("OpenTelemetry instrumentation disabled: OTEL_ENABLED=False")
            return

        # Instrument async operations
        AsyncioInstrumentor().instrument()

        # Instrument databases
        PymongoInstrumentor().instrument()
        MilvusInstrumentor().instrument()
        RedisInstrumentor().instrument(request_hook=redis_request_hook)

        # Instrument HTTP clients
        RequestsInstrumentor().instrument(request_hook=requests_hook, response_hook=response_hook)
        HTTPXClientInstrumentor().instrument(
            request_hook=httpx_request_hook,
            response_hook=httpx_response_hook,
            async_request_hook=httpx_async_request_hook,
            async_response_hook=httpx_async_response_hook,
        )
        AioHttpClientInstrumentor().instrument(
            request_hook=aiohttp_request_hook,
            response_hook=aiohttp_response_hook,
        )

        # Instrument other libraries
        Jinja2Instrumentor().instrument()
        BotocoreInstrumentor().instrument()
        LlamaIndexInstrumentor().instrument()
        LoggingInstrumentor().instrument()

        # Configure the tracing and logging providers
        otel_settings.configure_tracing()
        otel_settings.configure_logging()

        logger.info("✅ Application instrumentation completed")

    def _uninstrument(self, **kwargs):
        """
        Uninstrument all the libraries.
        This allows for clean shutdown and re-instrumentation if needed.
        """
        logger.info("🔍 Uninstrumenting application...")

        AsyncioInstrumentor().uninstrument()
        PymongoInstrumentor().uninstrument()
        MilvusInstrumentor().uninstrument()
        RedisInstrumentor().uninstrument()
        RequestsInstrumentor().uninstrument()
        HTTPXClientInstrumentor().uninstrument()
        AioHttpClientInstrumentor().uninstrument()
        Jinja2Instrumentor().uninstrument()
        BotocoreInstrumentor().uninstrument()
        LlamaIndexInstrumentor().uninstrument()
        LoggingInstrumentor().uninstrument()

        logger.info("✅ Application uninstrumentation completed")
