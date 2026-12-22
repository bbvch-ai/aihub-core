from enum import StrEnum


class JqlSource(StrEnum):
    """Who wrote a condition. A user's own JQL is run as written or refused, never rewritten by the model."""

    USER = "user"
    GENERATED = "generated"
