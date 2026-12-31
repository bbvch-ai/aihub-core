import copy
from collections.abc import Sequence
from typing import override

from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.util import BoundedList
from opentelemetry.trace import Status

from swiss_ai_hub.core.infrastructure.opentelemetry.redacted_attributes import RedactedAttributes
from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor


class RedactingSpanExporter(SpanExporter):
    """
    Masks credentials in every span right before it leaves the process. Spans come from our decorators, from library
    instrumentation and from recorded exceptions alike, and this is the one place all of them pass.
    """

    def __init__(self, exporter: SpanExporter, redactor: TelemetryRedactor) -> None:
        self._exporter = exporter
        self._redactor = redactor

    @override
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._exporter.export([self._redacted(span) for span in spans])

    @override
    def shutdown(self) -> None:
        self._exporter.shutdown()

    @override
    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)

    def _redacted(self, span: ReadableSpan) -> ReadableSpan:
        """A copy, because other span processors still hold the original."""
        redacted = copy.copy(span)
        redacted._name = self._redactor.redact(span.name)
        redacted._attributes = RedactedAttributes.of(span.attributes, span.dropped_attributes, self._redactor)
        redacted._events = BoundedList.from_seq(None, [self._redacted_event(event) for event in span.events])
        redacted._events.dropped = span.dropped_events
        if span.status.description:
            redacted._status = Status(span.status.status_code, self._redactor.redact_text(span.status.description))
        return redacted

    def _redacted_event(self, event: Event) -> Event:
        return Event(
            name=self._redactor.redact(event.name),
            attributes=RedactedAttributes.of(event.attributes, event.dropped_attributes, self._redactor),
            timestamp=event.timestamp,
        )
