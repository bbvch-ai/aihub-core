from enum import StrEnum


class NoticeSeverity(StrEnum):
    """How a client styles a notice. A failure is never a notice: it ends the run as an `ExceptionEvent`."""

    INFO = "info"
    WARNING = "warning"
