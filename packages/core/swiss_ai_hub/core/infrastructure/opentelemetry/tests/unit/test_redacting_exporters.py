import logging
from collections.abc import Generator
from unittest.mock import MagicMock, patch

import pytest
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.trace import SpanLimits, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from swiss_ai_hub.core.infrastructure.opentelemetry.aihub_instrumentor import redis_request_hook
from swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings import OpenTelemetrySettings
from swiss_ai_hub.core.infrastructure.opentelemetry.redacting_log_exporter import RedactingLogExporter
from swiss_ai_hub.core.infrastructure.opentelemetry.redacting_span_exporter import RedactingSpanExporter
from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor

pytestmark = pytest.mark.unit

_SETTINGS_MODULE = "swiss_ai_hub.core.infrastructure.opentelemetry.open_telemetry_settings"
_SECRET = "sk-Zx81-made-up_token-value-for-tests"


@pytest.fixture
def spans() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture
def tracer_provider(spans: InMemorySpanExporter) -> TracerProvider:
    provider = TracerProvider(span_limits=SpanLimits(max_attributes=3, max_events=2))
    provider.add_span_processor(SimpleSpanProcessor(RedactingSpanExporter(spans, TelemetryRedactor(set()))))
    return provider


@pytest.fixture
def exported_logs() -> InMemoryLogRecordExporter:
    return InMemoryLogRecordExporter()


@pytest.fixture
def exporting_logger(exported_logs: InMemoryLogRecordExporter) -> Generator[logging.Logger]:
    provider = LoggerProvider()
    provider.add_log_record_processor(
        SimpleLogRecordProcessor(RedactingLogExporter(exported_logs, TelemetryRedactor(set())))
    )
    logger = logging.getLogger("test_redacting_exporters")
    handler = LoggingHandler(logger_provider=provider)
    logger.addHandler(handler)
    yield logger
    logger.removeHandler(handler)


def _fail_in_a_span_full_of_credentials(tracer_provider: TracerProvider) -> None:
    with tracer_provider.get_tracer("test").start_as_current_span(f"call {_SECRET}") as span:
        span.set_attributes({"input.value": f"use {_SECRET}", "headers": [f"Bearer {_SECRET}"], "count": 3})
        span.add_event("sent", {"payload": _SECRET})
        raise ValueError(f"rejected {_SECRET}")


def test_no_part_of_an_exported_span_holds_a_credential(
    spans: InMemorySpanExporter, tracer_provider: TracerProvider
) -> None:
    with pytest.raises(ValueError):
        _fail_in_a_span_full_of_credentials(tracer_provider)

    exported = spans.get_finished_spans()[0]
    assert _SECRET not in exported.to_json()
    assert exported.attributes["count"] == 3
    assert [event.name for event in exported.events] == ["sent", "exception"]
    assert "rejected" in exported.status.description


def test_an_exported_span_still_reports_what_was_dropped_from_it(
    spans: InMemorySpanExporter, tracer_provider: TracerProvider
) -> None:
    with tracer_provider.get_tracer("test").start_as_current_span("call") as span:
        span.set_attributes({str(number): number for number in range(5)})
        for number in range(5):
            span.add_event(str(number))

    exported = spans.get_finished_spans()[0]
    assert (exported.dropped_attributes, exported.dropped_events) == (2, 3)


def test_no_part_of_an_exported_log_record_holds_a_credential(
    exported_logs: InMemoryLogRecordExporter, exporting_logger: logging.Logger
) -> None:
    try:
        raise RuntimeError(f"rejected {_SECRET}")
    except RuntimeError:
        exporting_logger.exception("calling with %s", _SECRET, extra={"api_key": "hunter2"})

    record = exported_logs.get_finished_logs()[0]
    assert _SECRET not in record.to_json()
    assert "hunter2" not in record.to_json()
    assert record.log_record.attributes["exception.type"] == "RuntimeError"


def test_a_redis_span_names_the_command_and_key_but_no_value() -> None:
    span = MagicMock()

    redis_request_hook(span, MagicMock(), ("HSET", "run:1", "_aihub_headers", "forwarded-user-token"), {})

    attributes = span.set_attributes.call_args.args[0]
    assert attributes["db.statement"] == "HSET run:1"
    assert attributes["db.operation"] == "HSET"


@pytest.fixture
def enabled_settings() -> OpenTelemetrySettings:
    return OpenTelemetrySettings(
        ENABLED=True,
        EXPORTER_OTLP_ENDPOINT="http://collector.test:4317",
        RESOURCE_SERVICE_NAME="service",
        RESOURCE_SERVICE_VERSION="1",
        RESOURCE_SERVICE_NAMESPACE="test",
    )


def test_a_service_exports_its_spans_through_the_redaction(enabled_settings: OpenTelemetrySettings) -> None:
    with patch(f"{_SETTINGS_MODULE}.BatchSpanProcessor") as processor, patch(f"{_SETTINGS_MODULE}.trace"):
        enabled_settings.configure_tracing()

    assert isinstance(processor.call_args.args[0], RedactingSpanExporter)


def test_a_service_exports_its_logs_through_the_redaction(enabled_settings: OpenTelemetrySettings) -> None:
    with (
        patch(f"{_SETTINGS_MODULE}.BatchLogRecordProcessor") as processor,
        patch(f"{_SETTINGS_MODULE}.set_logger_provider"),
        patch.object(OpenTelemetrySettings, "_attach_handler"),
    ):
        enabled_settings.configure_logging()

    assert isinstance(processor.call_args.args[0], RedactingLogExporter)
