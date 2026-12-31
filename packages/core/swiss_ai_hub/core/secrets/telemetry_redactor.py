import os
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, ClassVar, Self

from swiss_ai_hub.core.secrets.named_secret_masker import NamedSecretMasker
from swiss_ai_hub.core.secrets.secret_redactor import SecretRedactor
from swiss_ai_hub.core.settings.environment_settings import DOCKER_SECRETS_DIR


class TelemetryRedactor:
    """
    Masks credentials in everything a service logs or traces, whichever code path put them there.

    ``SecretRedactor`` knows the secrets of one run. This one has no run to ask, so it recognises a credential by the
    value of a secret setting of the process, by its shape (``sk-``, ``Bearer``, JWT, ciphertext), or by the name it is
    stored under (``client_secret=…``, ``"password": "…"``). A secret with an unknown shape under a harmless name
    still gets through, so code that handles secrets keeps them in ``SecretStr``.
    """

    MASK: ClassVar[str] = SecretRedactor.REDACTED
    # Development defaults such as `admin` or `postgres` are also ordinary words in log lines.
    MIN_SETTING_LENGTH: ClassVar[int] = 16

    _SECRET_SETTING: ClassVar[re.Pattern[str]] = re.compile(
        r"(?<!PUBLIC)_(?:TOKEN|SECRET|PASSWORD|KEY)$", re.IGNORECASE
    )
    # Each with a piece of lowercase text it cannot match without: looking for that first is far cheaper than running
    # every pattern over a long prompt.
    _SHAPES: ClassVar[tuple[tuple[str, re.Pattern[str]], ...]] = (
        (
            "private key",
            re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
        ),
        ("sk-", re.compile(r"(?<![A-Za-z0-9])sk-[\w-]{12,}")),
        ("eyj", re.compile(r"(?<![A-Za-z0-9])eyJ[\w-]{10,}(?:\.[\w-]*){0,2}")),
        ("enc:v1:", re.compile(r"enc:v1:[\w+/=-]+")),
        # Not the port of `http://localhost:3333?mail=joe@example.com`.
        ("://", re.compile(r"(?<=://)(?P<keep>[^\s/:@?]*:)(?!\d{1,5}\?)[^\s/@]+(?=@)")),
        ("://", re.compile(r"(?<=://)[^\s/:@?]{16,}(?=@)")),
        ("=", re.compile(r"(?P<keep>[?&](?:code|key|sig|signature|x-amz-signature)=)[^\s&\"'\\]+", re.IGNORECASE)),
        # Not the `authorization_uri="https…"` of a WWW-Authenticate challenge.
        ("bearer", re.compile(r"(?P<keep>\bbearer\s+)[\w.~+/-]{16,}+(?!=[\"']\w)={0,2}", re.IGNORECASE)),
    )

    def __init__(self, known_secrets: Annotated[set[str], "Plaintext values to mask wherever they appear"]) -> None:
        self._known_secrets = SecretRedactor(known_secrets)
        self._named_secrets = NamedSecretMasker(self.MASK)

    @classmethod
    def from_settings(cls, settings: Annotated[Mapping[str, str], "Raw setting values by variable name"]) -> Self:
        """Quotes come off as ``EnvironmentSettings`` takes them off, so the value masked is the one in use."""
        values = {value.strip().strip("'\"") for name, value in settings.items() if cls._SECRET_SETTING.search(name)}
        return cls({value for value in values if len(value) >= cls.MIN_SETTING_LENGTH})

    @classmethod
    @lru_cache(maxsize=1)
    def for_process(cls) -> Self:
        return cls.from_settings({**cls._docker_secrets(DOCKER_SECRETS_DIR), **os.environ})

    @staticmethod
    def _docker_secrets(directory: Path) -> dict[str, str]:
        if not directory.is_dir():
            return {}
        return {file.name: file.read_text(encoding="utf-8") for file in directory.iterdir() if file.is_file()}

    def redact_text(self, text: Annotated[str, "Free text that may quote a credential"]) -> str:
        text = self._known_secrets.redact_text(text)
        lowered = text.lower()
        for literal, pattern in self._SHAPES:
            if literal in lowered:
                text = pattern.sub(self._masked, text)
        return self._named_secrets.mask(text)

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
        if value and not isinstance(value, bool | int | float) and self._named_secrets.is_secret_name(str(name)):
            return self.MASK
        return self.redact(value)

    @classmethod
    def _masked(cls, match: re.Match[str]) -> str:
        return f"{match.groupdict().get('keep') or ''}{cls.MASK}"
