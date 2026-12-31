import re
from collections.abc import Iterator
from typing import Annotated, ClassVar


class NamedSecretMasker:
    """
    Masks values stored under a secret name in free text: ``client_secret=…``, ``"password": "…"``, header dumps.

    Looks for the few words such names contain first and only inspects the text around each hit. Running the full
    patterns over a long prompt would hold the interpreter lock long enough to stall a service's event loop.
    """

    _KEY_NAMES: ClassVar[str] = r"(?:api|access|account|private|secret|master|signing|shared|encryption)[_-]?key"
    _HINT: ClassVar[re.Pattern[str]] = re.compile(r"pass|secret|key|token|authorization|cookie")
    _HINT_ANY_CASE: ClassVar[re.Pattern[str]] = re.compile(_HINT.pattern, re.IGNORECASE)
    _LONGEST_NAME_PREFIX: ClassVar[int] = len("encryption_")
    _LONGEST_NAME_REST: ClassVar[int] = len("authorization")
    # `invalid_token: The access token expired` is an error code, not a named value, so a bare `token` is only a name
    # where it cannot be prose.
    _NAME: ClassVar[re.Pattern[str]] = re.compile(
        rf"(?P<header>authorization|cookie)|{_KEY_NAMES}|pass(?:word|wd|phrase)|secret|token[_-](?:value|str)"
        r"|(?:access|refresh|(?<!val)id|user|auth|bearer|session|api|superuser)[_-]?token|(?P<any_token>token)",
        re.IGNORECASE,
    )
    _FIELD: ClassVar[re.Pattern[str]] = re.compile(rf"(?:{_NAME.pattern})$", re.IGNORECASE)
    # Besides `name: value` and `name=value`: a raw header pair, and the line pydantic prints below a field's name.
    _SEPARATOR: ClassVar[re.Pattern[str]] = re.compile(
        r"(?P<name_quote>\\*[\"'])?\s*(?P<operator>[:=])[ \t]*|[\"'],\s*(?=b[\"'])|\n[^\n]*?input_value="
    )
    _OPENING_QUOTE: ClassVar[re.Pattern[str]] = re.compile(r"(?:[\[(]\s*)?b?(?P<quote>\\*[\"'])")
    _NOT_A_SECRET: ClassVar[re.Pattern[str]] = re.compile(
        r"(?:none|null|true|false)\b|secretstr\(|[\[({]", re.IGNORECASE
    )
    _NUMBER: ClassVar[re.Pattern[str]] = re.compile(r"-?\d+(?:\.\d+)?(?=[\s,;&)}\]]|$)")
    _BARE_VALUE: ClassVar[re.Pattern[str]] = re.compile(r"[^\s\"'\\,;&]+")
    # Runs to the end of the line or of the string around it. A quote right after `=` opens a parameter of the header.
    _BARE_HEADER: ClassVar[re.Pattern[str]] = re.compile(r"(?:[^\r\n\"'\\]|(?<==)\\*[\"'][^\r\n\"'\\]*(?:\\*[\"'])?)+")

    def __init__(self, mask: Annotated[str, "What a secret value is replaced with"]) -> None:
        self._mask = mask

    @classmethod
    def is_secret_name(cls, name: Annotated[str, "A field or attribute name"]) -> bool:
        return cls._FIELD.search(name) is not None

    def mask(self, text: str) -> str:
        pieces: list[str] = []
        copied_until = 0
        for hint in self._hints(text):
            if hint < copied_until:
                continue
            span = self._value_span(text, max(copied_until, hint - self._LONGEST_NAME_PREFIX), hint)
            if span is not None:
                pieces += [text[copied_until : span[0]], self._mask]
                copied_until = span[1]
        return "".join([*pieces, text[copied_until:]])

    @classmethod
    def _hints(cls, text: str) -> Iterator[int]:
        lowered = text.lower()
        # Lowercasing lengthens a few characters, which would shift every position after them.
        aligned = len(lowered) == len(text)
        matches = cls._HINT.finditer(lowered) if aligned else cls._HINT_ANY_CASE.finditer(text)
        return (match.start() for match in matches)

    @classmethod
    def _value_span(cls, text: str, search_from: int, hint: int) -> tuple[int, int] | None:
        for name in cls._names_around(text, search_from, hint):
            separator = cls._SEPARATOR.match(text, name.end())
            if separator is not None:
                return cls._value_span_after(text, name, separator)
        return None

    @classmethod
    def _names_around(cls, text: str, search_from: int, hint: int) -> Iterator[re.Match[str]]:
        """Only names that include the hint: an earlier word like `token` in `bad token, api_key=…` has had its turn.
        Names overlap too, so `user_token_value` is read both as `user_token` and as `token_value`."""
        end = hint + cls._LONGEST_NAME_REST
        yield from (name for name in cls._NAME.finditer(text, search_from, end) if name.start() <= hint < name.end())
        name_at_hint = cls._NAME.match(text, hint, end)
        if name_at_hint is not None:
            yield name_at_hint

    @classmethod
    def _value_span_after(cls, text: str, name: re.Match[str], separator: re.Match[str]) -> tuple[int, int] | None:
        opening = cls._OPENING_QUOTE.match(text, separator.end())
        if opening is not None:
            start = opening.end()
            end = cls._closing_quote(text, start, opening["quote"])
        else:
            start = separator.end()
            end = cls._bare_value_end(text, start, name, separator)
        return (start, end) if end > start else None

    @staticmethod
    def _closing_quote(text: str, start: int, quote: str) -> int:
        """Carries exactly as many backslashes as the opening one, so JSON nested in a string is matched too. Without
        one the text was cut off inside the secret."""
        position = text.find(quote, start)
        while position > start and text[position - 1] == "\\":
            position = text.find(quote, position + len(quote))
        return len(text) if position == -1 else position

    @classmethod
    def _bare_value_end(cls, text: str, start: int, name: re.Match[str], separator: re.Match[str]) -> int:
        if cls._NOT_A_SECRET.match(text, start):
            return start
        if name["any_token"] and separator["operator"] != "=":
            return start
        if (name["any_token"] or separator["name_quote"]) and cls._NUMBER.match(text, start):
            return start
        value = (cls._BARE_HEADER if name["header"] else cls._BARE_VALUE).match(text, start)
        return value.end() if value else start
