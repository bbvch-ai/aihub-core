import logging
from typing import override

from opentelemetry import trace


class TraceContextLogFilter(logging.Filter):
    """
    Adds `trace_context` (` [trace_id=… span_id=…]`, or empty outside a span) to every record, so a console log line
    can be joined to its trace in the log store. Reads the active span itself rather than relying on
    LoggingInstrumentor, so it also works in services that never call AihubInstrumentor.
    """

    @override
    def filter(self, record: logging.LogRecord) -> bool:
        span_context = trace.get_current_span().get_span_context()
        record.trace_context = (
            f" [trace_id={trace.format_trace_id(span_context.trace_id)} "
            f"span_id={trace.format_span_id(span_context.span_id)}]"
            if span_context.is_valid
            else ""
        )
        return True
