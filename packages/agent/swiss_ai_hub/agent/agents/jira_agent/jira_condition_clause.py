import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken

_FIELD_NOISE = re.compile(r"\s+|/s$")
_BEFORE_A_DATE = {"after", "before", "during", "on"}
_BEFORE_A_VALUE = {"from", "to", "by"}
_SYNTAX = {"is", "in", "not", "was", "changed", "empty", "null"}


class JiraConditionClause(BaseModel):
    """One `field operator value` of a JQL condition, read without Jira. It is used to find out what a condition asks
    for, never to change it."""

    model_config = ConfigDict(frozen=True)

    field: Annotated[str, Field(description="The field in small letters and without spaces, e.g. fixversion.")]
    tokens: Annotated[list[JiraJqlToken], Field(description="Everything after the field.")]
    under_not: Annotated[bool, Field(description="Whether a NOT stands right before the clause.")] = False

    @classmethod
    def read(cls, condition: Annotated[str, "A JQL condition"]) -> list[Self]:
        tokens = JiraJqlToken.scan(condition)
        clauses, index, under_not = [], 0, False
        while index < len(tokens):
            token = tokens[index]
            if token.join == "not":
                under_not = not under_not
            elif not token.is_operator("("):
                if token.join is None and token.kind != "operator":
                    end = cls._end(tokens, index + 1)
                    clauses.append(
                        cls(field=cls._field(token), tokens=tokens[index + 1 : end], under_not=under_not),
                    )
                    index = end - 1
                under_not = False
            index += 1
        return clauses

    @property
    def values(self) -> list[str]:
        """The values the clause names: not EMPTY, no function and no date after AFTER, BEFORE, DURING or ON."""
        return self._values(self.tokens)

    @property
    def changed_by(self) -> list[str]:
        """The people of `status CHANGED BY "Anna"` or `status WAS Done BY "Anna"`."""
        start = next((index for index, token in enumerate(self.tokens) if token.keyword == "by"), len(self.tokens))
        return self._values(self.tokens[start:])

    @property
    def excludes(self) -> bool:
        """`!=`, `!~` and `not in` exclude, and so does any other operator right after a NOT."""
        negated = any(token.is_operator("!=", "!~") or token.keyword == "not" for token in self.tokens)
        return negated != self.under_not

    @property
    def about_the_past(self) -> bool:
        return self.has("was", "changed")

    def has(self, *keywords: Annotated[str, "Words of JQL, in small letters"]) -> bool:
        return any(token.keyword in keywords for token in self.tokens if token.keyword)

    def calls(self, function: Annotated[str, "A function's name in small letters"]) -> bool:
        return any(
            token.keyword == function and self._opens(self.tokens, index) for index, token in enumerate(self.tokens)
        )

    @staticmethod
    def _field(token: JiraJqlToken) -> str:
        return _FIELD_NOISE.sub("", token.value.lower())

    @staticmethod
    def _end(tokens: Sequence[JiraJqlToken], start: int) -> int:
        """Where the clause that began before `start` ends: at an AND or OR, or at the parenthesis around it."""
        depth = 0
        for index in range(start, len(tokens)):
            token = tokens[index]
            if depth == 0 and (token.is_operator(")") or token.join in ("and", "or")):
                return index
            depth += token.is_operator("(") - token.is_operator(")")
        return len(tokens)

    @classmethod
    def _values(cls, tokens: Sequence[JiraJqlToken]) -> list[str]:
        found, dated, index = [], False, 0
        while index < len(tokens):
            token = tokens[index]
            if token.keyword in _BEFORE_A_DATE | _BEFORE_A_VALUE:
                dated = token.keyword in _BEFORE_A_DATE
            elif token.keyword and token.keyword not in _SYNTAX and cls._opens(tokens, index):
                while index + 1 < len(tokens) and not tokens[index].is_operator(")"):
                    index += 1
            elif token.kind != "operator" and token.keyword not in _SYNTAX and not dated:
                found.append(token.value)
            index += 1
        return found

    @staticmethod
    def _opens(tokens: Sequence[JiraJqlToken], index: int) -> bool:
        return index + 1 < len(tokens) and tokens[index + 1].is_operator("(")
