import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

_TOKEN = re.compile(
    r"\s*(?:(?P<quoted>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
    r"|(?P<operator>!=|!~|<=|>=|&&|\|\||[=~<>(),!|&])"
    r"|(?P<word>[^\s\"'()=!~<>,;?`&|“”„«»‹›‘‚]+))",
    re.DOTALL,
)
_ESCAPED = re.compile(r"\\(.)", re.DOTALL)
_JOINS: dict[str, Literal["and", "or", "not"]] = {
    "and": "and",
    "&&": "and",
    "&": "and",
    "or": "or",
    "||": "or",
    "|": "or",
    "not": "not",
    "!": "not",
}


class JiraJqlToken(BaseModel):
    """One word, quoted string or operator of a JQL condition, with where it stands in the text."""

    model_config = ConfigDict(frozen=True)

    kind: Annotated[Literal["quoted", "operator", "word"], Field(description="What it is.")]
    text: Annotated[str, Field(description="As written, a quoted string with its quotes.")]
    start: Annotated[int, Field(description="Where it begins in the text.")]
    end: Annotated[int, Field(description="Where the text goes on after it.")]

    @classmethod
    def at(
        cls,
        text: Annotated[str, "A condition, or a message that may hold one"],
        position: Annotated[int, "Where to read, whitespace before the token included"],
    ) -> Self | None:
        """None at the end and at a character JQL has no use for outside quotes, such as a question mark."""
        found = _TOKEN.match(text, position)
        if found is None:
            return None
        kind = found.lastgroup
        return cls(kind=kind, text=found[kind], start=found.start(kind), end=found.end(kind))

    @classmethod
    def scan(cls, condition: Annotated[str, "A JQL condition"]) -> list[Self]:
        """Every token of the condition; characters that belong to none are skipped."""
        tokens, position = [], 0
        while position < len(condition):
            token = cls.at(condition, position)
            if token is not None:
                tokens.append(token)
            position = token.end if token is not None else position + 1
        return tokens

    @property
    def keyword(self) -> str:
        """The word in small letters; empty for a quoted string, in which AND or EMPTY is a value like any other."""
        return self.text.lower() if self.kind == "word" else ""

    @property
    def join(self) -> Literal["and", "or", "not"] | None:
        return None if self.kind == "quoted" else _JOINS.get(self.text.lower())

    @property
    def value(self) -> str:
        """The text without its quotes and escapes."""
        return _ESCAPED.sub(r"\1", self.text[1:-1]) if self.kind == "quoted" else self.text

    def is_operator(self, *operators: Annotated[str, "The operators to compare with, e.g. !="]) -> bool:
        return self.kind == "operator" and self.text in operators
