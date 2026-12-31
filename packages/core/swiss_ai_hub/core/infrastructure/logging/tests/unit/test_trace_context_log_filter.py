import logging
import re

import pytest
from opentelemetry.sdk.trace import TracerProvider

from swiss_ai_hub.core.infrastructure.logging.trace_context_log_filter import TraceContextLogFilter

pytestmark = pytest.mark.unit

_FORMAT = "%(name)s%(trace_context)s %(levelname)s: %(message)s"


def _format(record: logging.LogRecord) -> str:
    TraceContextLogFilter().filter(record)
    return logging.Formatter(_FORMAT).format(record)


def _record() -> logging.LogRecord:
    return logging.LogRecord("svc", logging.INFO, __file__, 1, "hello", None, None)


def test_line_inside_a_span_carries_the_trace_and_span_id() -> None:
    """The log store links a line to its trace by matching `trace_id=<32 hex>`, so the token's shape is a contract."""
    with TracerProvider().get_tracer(__name__).start_as_current_span("request") as span:
        line = _format(_record())

    span_context = span.get_span_context()
    assert f"trace_id={span_context.trace_id:032x}" in line
    assert f"span_id={span_context.span_id:016x}" in line
    assert re.search(r"trace_id=([0-9a-f]{32})", line)


def test_line_outside_a_span_has_no_trace_context() -> None:
    assert _format(_record()) == "svc INFO: hello"
