import json
from typing import Annotated, Any, ClassVar, Self

from swiss_ai_hub.core.secrets.secret_path_transformer import SecretPathTransformer

_REDACTED = "••••••••"


class SecretRedactor:
    """
    Removes a run's decrypted secret values from what is traced or logged about it.

    Secrets are matched by value, since they surface in free text too (an error message, a step argument rendered
    with ``str``). A value shorter than ``MIN_SUBSTRING_LENGTH`` is only replaced where it is the whole string: as a
    substring, a short password like ``admin`` would blank out unrelated words. Each secret is also matched as
    ``repr`` and JSON write it: a backslash or quote in it is escaped there, so the plain value no longer matches.
    """

    MIN_SUBSTRING_LENGTH: ClassVar[int] = 8
    REDACTED: ClassVar[str] = _REDACTED

    def __init__(self, secrets: Annotated[set[str], "Plaintext secret values to keep out of the output"]) -> None:
        values = {secret for secret in secrets if secret}
        self._whole_values = frozenset(form for secret in values for form in self._rendered_forms(secret))
        self._substrings = sorted(
            {
                form
                for secret in values
                if len(secret) >= self.MIN_SUBSTRING_LENGTH
                for form in self._rendered_forms(secret)
            },
            key=len,
            reverse=True,
        )

    @staticmethod
    def _rendered_forms(secret: str) -> set[str]:
        """The secret itself and its escaped forms inside a quoted ``repr`` or a JSON string."""
        return {
            secret,
            repr(secret)[1:-1],
            json.dumps(secret)[1:-1],
            json.dumps(secret, ensure_ascii=False)[1:-1],
        }

    @classmethod
    def none(cls) -> Self:
        return cls(set())

    @classmethod
    def from_config(
        cls,
        config: Annotated[dict[str, Any], "Configuration with its secrets decrypted"],
        paths: Annotated[set[str], "Dotted paths of the secret fields"],
    ) -> Self:
        return cls(
            {
                value
                for path in paths
                for value in SecretPathTransformer.values_at(config, path)
                if isinstance(value, str)
            }
        )

    @property
    def is_empty(self) -> bool:
        return not self._whole_values

    def redact(self, value: Annotated[Any, "Any JSON-like value: strings, dicts, lists, tuples, scalars"]) -> Any:
        if self.is_empty:
            return value
        if isinstance(value, str):
            return self.redact_text(value)
        if isinstance(value, dict):
            return {key: self.redact(item) for key, item in value.items()}
        if isinstance(value, list | tuple):
            return [self.redact(item) for item in value]
        return value

    def redact_text(self, text: Annotated[str, "Free text that may quote a secret"]) -> str:
        if text in self._whole_values:
            return _REDACTED
        for secret in self._substrings:
            text = text.replace(secret, _REDACTED)
        return text

    def reveals(self, text: Annotated[str, "Free text to check"]) -> bool:
        return self.redact_text(text) != text
