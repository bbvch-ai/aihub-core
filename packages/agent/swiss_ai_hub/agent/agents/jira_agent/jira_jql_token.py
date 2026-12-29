import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field

_TOKEN = re.compile(
    r"(?P<quoted>\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*')"
    r"|(?P<operator>!=|!~|<=|>=|&&|\|\||[=~<>(),!|&])"
    r"|(?P<word>[^\s\"'()=!~<>,;?`&|“”„«»‹›‘‚]+)",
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
    """One word, quoted string or operator of a JQL condition."""

    model_config = ConfigDict(frozen=True)

    kind: Annotated[Literal["quoted", "operator", "word"], Field(description="What it is.")]
    text: Annotated[str, Field(description="As written, a quoted string with its quotes.")]

    @classmethod
    def scan(cls, condition: Annotated[str, "A JQL condition"]) -> list[Self]:
        """Every token of the condition; characters that belong to none are skipped."""
        return [cls(kind=found.lastgroup, text=found[found.lastgroup]) for found in _TOKEN.finditer(condition)]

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
