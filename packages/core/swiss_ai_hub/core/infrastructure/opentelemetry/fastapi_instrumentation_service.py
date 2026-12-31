import logging

from fastapi import FastAPI
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.metrics import NoOpMeterProvider

from swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings import OpenTelemetrySettings

logger = logging.getLogger(__name__)

# Bounded allowlist of request headers captured as span attributes. Capturing every
# header ([".*"]) added high-cardinality attributes (user-agent, traceparent, cookie,
# content-length) that inflated trace/metric cardinality — see issue #1496.
CAPTURED_REQUEST_HEADERS = ["content-type", "accept", "accept-language"]


class FastApiInstrumentationService:
    """
    Server spans for every FastAPI service, so an incoming request is the root of the trace its outgoing calls,
    NATS messages and log lines join.
    """

    @staticmethod
    def instrument(app: FastAPI) -> None:
        otel_settings = OpenTelemetrySettings()

        if not otel_settings.ENABLED:
            logger.info("OpenTelemetry instrumentation disabled: OTEL_ENABLED=False")
            return

        # Metrics are a separate opt-in from tracing (OTEL_METRICS_ENABLED, default off): the
        # FastAPI/ASGI auto-instrumentation's request-count/duration histograms were the
        # unbounded, high-cardinality metric source behind issue #1496. configure_metrics()
        # returns None (NoOpMeterProvider fallback) unless explicitly enabled.
        meter_provider = otel_settings.configure_metrics() or NoOpMeterProvider()

        FastAPIInstrumentor.instrument_app(
            app,
            exclude_spans=["receive", "send"],
            http_capture_headers_server_request=CAPTURED_REQUEST_HEADERS,
            meter_provider=meter_provider,
        )
        logger.info("FastAPI application instrumented with OpenTelemetry")
