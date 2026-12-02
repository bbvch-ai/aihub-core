from typing import Annotated, Any, ClassVar, Self

from swiss_ai_hub.core.secrets.secret_path_transformer import SecretPathTransformer

_REDACTED = "••••••••"


class SecretRedactor:
    """
    Removes a run's decrypted secret values from what is traced or logged about it.

    Secrets are matched by value, since they surface in free text too (an error message, a step argument rendered
    with ``str``). A value shorter than ``MIN_SUBSTRING_LENGTH`` is only replaced where it is the whole string: as a
    substring, a short password like ``admin`` would blank out unrelated words.
    """

    MIN_SUBSTRING_LENGTH: ClassVar[int] = 8
    REDACTED: ClassVar[str] = _REDACTED

    def __init__(self, secrets: Annotated[set[str], "Plaintext secret values to keep out of the output"]) -> None:
        values = {secret for secret in secrets if secret}
        self._whole_values = frozenset(values)
        self._substrings = sorted(
            (secret for secret in values if len(secret) >= self.MIN_SUBSTRING_LENGTH), key=len, reverse=True
        )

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
