import copy
import logging
from collections.abc import Callable, Mapping
from typing import Any, Self

from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor


class RedactingLogRecordFactory:
    """
    Masks credentials when a log record is created, so every handler prints the masked text: ours, and the ones the
    ASGI server gives its own loggers.
    """

    _EXCEPTION_FORMATTER = logging.Formatter()
    _WITHHELD = "[log message withheld: masking its credentials failed]"

    def __init__(self, create_record: Callable[..., logging.LogRecord], redactor: TelemetryRedactor) -> None:
        self._create_record = create_record
        self._redactor = redactor

    @classmethod
    def install(cls, redactor: TelemetryRedactor) -> Self:
        factory = cls(logging.getLogRecordFactory(), redactor)
        logging.setLogRecordFactory(factory)
        return factory

    def __call__(self, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = self._create_record(*args, **kwargs)
        try:
            self._redact_message(record)
            self._redact_exception(record)
        except Exception as error:
            # Logging must not raise in the code that logs, and the unmasked message must not get out either.
            record.msg, record.args = f"{self._WITHHELD} ({type(error).__name__})", None
            record.exc_info = record.exc_text = record.stack_info = None
        return record

    def _redact_message(self, record: logging.LogRecord) -> None:
        """Arguments are masked in place first: some formatters, like uvicorn's access log, read them by position. Only
        a credential that shows up once message and arguments are joined replaces both by the finished text."""
        if isinstance(record.args, Mapping):
            record.args = self._masked_mapping(record.args)
        elif record.args:
            record.args = tuple(self._masked_argument(arg) for arg in record.args)
        try:
            message = record.getMessage()
        except Exception:
            # A message that does not fit its arguments is reported by the handler, which prints it unformatted.
            record.msg = self._redactor.redact(record.msg)
            record.args = self._masked_representations(record.args)
            return
        redacted = self._redactor.redact_text(message)
        if redacted != message:
            record.msg, record.args = redacted, None

    def _masked_representations(self, args: Any) -> Any:
        if isinstance(args, Mapping):
            return {name: self._masked_representation(value) for name, value in args.items()}
        return tuple(self._masked_representation(arg) for arg in args)

    def _masked_representation(self, argument: Any) -> Any:
        return argument if isinstance(argument, str | int | float) else self._redactor.redact_text(repr(argument))

    def _masked_argument(self, argument: Any) -> Any:
        """The original when nothing is masked: a string enum prints differently from the plain string it equals."""
        if not isinstance(argument, str):
            return argument
        redacted = self._redactor.redact_text(argument)
        return argument if redacted == argument else redacted

    def _masked_mapping(self, args: Mapping[str, Any]) -> Mapping[str, Any]:
        """Keeps the mapping's own class, because gunicorn's access log relies on one that fills in missing keys."""
        texts = {name: value for name, value in args.items() if isinstance(value, str)}
        masked = {name: value for name, value in self._redactor.redact_fields(texts).items() if value != texts[name]}
        if not masked:
            return args
        if not isinstance(args, dict):
            return {**args, **masked}
        copied = copy.copy(args)
        copied.update(masked)
        return copied

    def _redact_exception(self, record: logging.LogRecord) -> None:
        """`logging.Formatter` prints `exc_text` when it is set instead of rendering the exception itself."""
        if record.exc_info and record.exc_info[0] is not None:
            text = self._EXCEPTION_FORMATTER.formatException(record.exc_info)
            redacted = self._redactor.redact_text(text)
            if redacted != text:
                record.exc_text = redacted
        if record.stack_info:
            record.stack_info = self._redactor.redact_text(record.stack_info)
