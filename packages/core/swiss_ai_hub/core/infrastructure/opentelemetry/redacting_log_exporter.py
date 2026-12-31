import copy
from collections.abc import Sequence
from typing import override

from opentelemetry.sdk._logs import ReadableLogRecord
from opentelemetry.sdk._logs.export import LogRecordExporter, LogRecordExportResult

from swiss_ai_hub.core.infrastructure.opentelemetry.redacted_attributes import RedactedAttributes
from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor


class RedactingLogExporter(LogRecordExporter):
    """Masks credentials in every log record right before it leaves the process, exception and traceback included."""

    def __init__(self, exporter: LogRecordExporter, redactor: TelemetryRedactor) -> None:
        self._exporter = exporter
        self._redactor = redactor

    @override
    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        return self._exporter.export([self._redacted(record) for record in batch])

    @override
    def shutdown(self) -> None:
        self._exporter.shutdown()

    @override
    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self._exporter.force_flush(timeout_millis)

    def _redacted(self, record: ReadableLogRecord) -> ReadableLogRecord:
        redacted = copy.copy(record)
        log_record = copy.copy(record.log_record)
        log_record.body = self._redactor.redact(log_record.body)
        log_record.attributes = RedactedAttributes.of(log_record.attributes, record.dropped_attributes, self._redactor)
        object.__setattr__(redacted, "log_record", log_record)
        return redacted
