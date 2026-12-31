import os
import re
from collections.abc import Mapping
from functools import lru_cache
from typing import Annotated, Any, ClassVar, Self

from swiss_ai_hub.core.secrets.secret_redactor import SecretRedactor


class TelemetryRedactor:
    """
    Masks credentials in everything a service logs or traces, whichever code path put them there.

    ``SecretRedactor`` knows the secrets of one run. This one has no run to ask, so it recognises a credential by the
    value of a secret environment variable of the process, by its shape (``sk-``, ``Bearer``, JWT, ciphertext), or by
    the name it is stored under (``client_secret=…``, ``"password": "…"``). A secret with an unknown shape under a
    harmless name still gets through, so code that handles secrets keeps them in ``SecretStr``.
    """

    MASK: ClassVar[str] = SecretRedactor.REDACTED
    # Development defaults such as `admin` or `postgres` are also ordinary words in log lines.
    MIN_ENVIRONMENT_SECRET_LENGTH: ClassVar[int] = 16

    _SECRET_VARIABLE: ClassVar[re.Pattern[str]] = re.compile(r"(?<!PUBLIC)_(?:TOKEN|SECRET|PASSWORD|KEY)$")
    _SECRET_NAME: ClassVar[str] = (
        r"(?:pass(?:word|wd|phrase)|secret|authorization|cookie"
        r"|(?:api|access|private|secret|master|signing|encryption)[_-]?key"
        r"|(?:access|refresh|(?<!val)id|user|auth|bearer|session|api|superuser)[_-]?token"
        r"|token[_-](?:value|str))"
    )
    _SECRET_FIELD: ClassVar[re.Pattern[str]] = re.compile(rf"(?:{_SECRET_NAME}|(?:^|\.)token)$", re.IGNORECASE)
    # Each with a piece of lowercase text it cannot match without: looking for that first is far cheaper than running
    # every pattern over a long prompt.
    _TOKEN_SHAPES: ClassVar[tuple[tuple[str, re.Pattern[str]], ...]] = (
        (
            "private key",
            re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
        ),
        ("sk-", re.compile(r"(?<![A-Za-z0-9])sk-[\w-]{12,}")),
        ("eyj", re.compile(r"(?<![A-Za-z0-9])eyJ[\w-]{10,}(?:\.[\w-]*){0,2}")),
        ("enc:v1:", re.compile(r"enc:v1:[\w+/=-]+")),
        ("://", re.compile(r"(?<=://)(?P<keep>[^\s/:@]*:)[^\s/@]+(?=@)")),
        ("bearer", re.compile(r"(?P<keep>\bbearer\s+)[\w.~+/=-]{16,}", re.IGNORECASE)),
    )
    _SECRET_NAME_PARTS: ClassVar[tuple[str, ...]] = ("pass", "secret", "authorization", "cookie", "key", "token")
    _NAME_AND_SEPARATOR: ClassVar[str] = (
        rf"(?P<keep>(?:{_SECRET_NAME}|(?<=[\"'])token(?=\\*[\"'])|(?<=[?&])token(?==))\\*[\"']?\s*[:=][ \t]*"
    )
    # The closing quote carries as many backslashes as the opening one, so JSON nested in a string is matched too. A
    # missing one means the text was cut off inside the secret.
    _QUOTED_VALUE: ClassVar[re.Pattern[str]] = re.compile(
        rf"{_NAME_AND_SEPARATOR}b?(?P<quote>\\*[\"']))(?:(?!(?<!\\)(?P=quote)).)+", re.IGNORECASE | re.DOTALL
    )
    _BARE_VALUE: ClassVar[re.Pattern[str]] = re.compile(
        rf"{_NAME_AND_SEPARATOR}(?:(?:bearer|basic)\s+)?)"
        r"(?!(?:none|null|true|false)\b|secretstr\()[^\s\"'\\,;&(){}\[\]]+",
        re.IGNORECASE,
    )

    def __init__(self, known_secrets: Annotated[set[str], "Plaintext values to mask wherever they appear"]) -> None:
        self._known_secrets = SecretRedactor(known_secrets)

    @classmethod
    def from_environment(cls, environment: Mapping[str, str]) -> Self:
        return cls(
            {
                value
                for name, value in environment.items()
                if cls._SECRET_VARIABLE.search(name) and len(value) >= cls.MIN_ENVIRONMENT_SECRET_LENGTH
            }
        )

    @classmethod
    @lru_cache(maxsize=1)
    def for_process(cls) -> Self:
        return cls.from_environment(os.environ)

    def redact_text(self, text: Annotated[str, "Free text that may quote a credential"]) -> str:
        text = self._known_secrets.redact_text(text)
        lowered = text.lower()
        for literal, pattern in self._TOKEN_SHAPES:
            if literal in lowered:
                text = pattern.sub(self._masked, text)
        if any(part in lowered for part in self._SECRET_NAME_PARTS):
            text = self._BARE_VALUE.sub(self._masked, self._QUOTED_VALUE.sub(self._masked, text))
        return text

    def redact(self, value: Annotated[Any, "A log body or span attribute value"]) -> Any:
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, Mapping):
            return self.redact_fields(value)
        if isinstance(value, list | tuple):
            return [self.redact(item) for item in value]
        return value

    def redact_fields(self, fields: Annotated[Mapping[str, Any], "Values by field name"]) -> dict[str, Any]:
        return {name: self._redact_field(name, value) for name, value in fields.items()}

    def _redact_field(self, name: str, value: Any) -> Any:
        if isinstance(value, str) and value and self._SECRET_FIELD.search(str(name)):
            return self.MASK
        return self.redact(value)

    @classmethod
    def _masked(cls, match: re.Match[str]) -> str:
        return f"{match.groupdict().get('keep') or ''}{cls.MASK}"
