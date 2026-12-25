import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_jql_function import JiraJqlFunction
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken

_FIELD_NOISE = re.compile(r"\s+|/s$")
_BEFORE_A_DATE = {"after", "before", "during", "on"}
_BEFORE_A_VALUE = {"from", "to", "by"}
_SYNTAX = {"is", "in", "not", "was", "changed", "empty", "null"}


class JiraConditionClause(BaseModel):
    """One `field operator value` of a JQL condition, read without Jira."""

    model_config = ConfigDict(frozen=True)

    field: Annotated[str, Field(description="The field in small letters and without spaces, e.g. fixversion.")]
    tokens: Annotated[list[JiraJqlToken], Field(description="Everything after the field.")]
    under_not: Annotated[bool, Field(description="Whether the NOTs before it and around it turn it round.")] = False

    @classmethod
    def at(
        cls,
        tokens: Annotated[Sequence[JiraJqlToken], "All tokens of the condition"],
        index: Annotated[int, "Where the field stands"],
    ) -> tuple[Self, int]:
        """The clause that begins there, and where the condition goes on."""
        end = cls._end(tokens, index + 1)
        return cls(field=_FIELD_NOISE.sub("", tokens[index].value.lower()), tokens=list(tokens[index + 1 : end])), end

    @property
    def values(self) -> list[str]:
        """The values the clause names: not EMPTY, no function and no date after AFTER, BEFORE, DURING or ON."""
        return [token.value for token in self.value_tokens]

    @property
    def value_tokens(self) -> list[JiraJqlToken]:
        """The same with where each stands in the condition."""
        return self._value_tokens(self.tokens)

    @property
    def changed_by(self) -> list[str]:
        """The people of `status CHANGED BY "Anna"` or `status WAS Done BY "Anna"`."""
        start = next((index for index, token in enumerate(self.tokens) if token.keyword == "by"), len(self.tokens))
        return [token.value for token in self._value_tokens(self.tokens[start:])]

    @property
    def excludes(self) -> bool:
        """`!=`, `!~` and `not in` exclude, and so does any other operator under a NOT."""
        return self._operator_excludes != self.under_not

    @property
    def _operator_excludes(self) -> bool:
        return any(token.is_operator("!=", "!~") or token.keyword == "not" for token in self.tokens)

    @property
    def names_empty(self) -> bool:
        """`EMPTY`, or the word Jira has for a resolution that is empty."""
        unresolved = self.field == "resolution" and any(value.casefold() == "unresolved" for value in self.values)
        return unresolved or self.has("empty", "null")

    @property
    def leaves_out_values(self) -> bool:
        """`fixVersion != 1.0`, for which Jira finds no ticket whose field is empty."""
        named = bool(self.values or self.functions)
        return self.excludes and named and not self.names_empty and not self.about_the_past

    @property
    def about_the_past(self) -> bool:
        return self.has("was", "changed")

    def has(self, *keywords: Annotated[str, "Words of JQL, in small letters"]) -> bool:
        return any(token.keyword in keywords for token in self.tokens if token.keyword)

    @property
    def functions(self) -> list[JiraJqlFunction]:
        """Every function the clause calls, one inside another included."""
        return [
            JiraJqlFunction(
                name=token.text,
                has_argument=any(not next_token.is_operator(")") for next_token in self.tokens[index + 2 : index + 3]),
            )
            for index, token in enumerate(self.tokens)
            if token.keyword and token.keyword not in _SYNTAX and self._opens(self.tokens, index)
        ]

    def names_of(self, status: Annotated[JiraStatus, "A status of Jira's list"]) -> set[str]:
        """What a clause on the status, or on its category, can call it, in small letters."""
        by_category = self.field == "statuscategory"
        texts = (status.category, status.category_name) if by_category else (status.name, status.id)
        return {(text or "").casefold() for text in texts}

    def statuses_named(self, statuses: Annotated[Sequence[JiraStatus], "Jira's status list"]) -> set[str] | None:
        """The ids of the statuses the clause itself selects by today, None when it is about something else. A NOT
        before it is not looked at."""
        if self.field not in ("status", "statuscategory") or self.about_the_past or not self.values:
            return None
        named = {value.casefold() for value in self.values}
        chosen = {status.id for status in statuses if named & self.names_of(status)}
        return {status.id for status in statuses} - chosen if self._operator_excludes else chosen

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
    def _value_tokens(cls, tokens: Sequence[JiraJqlToken]) -> list[JiraJqlToken]:
        found, dated, index = [], False, 0
        while index < len(tokens):
            token = tokens[index]
            if token.keyword in _BEFORE_A_DATE | _BEFORE_A_VALUE:
                dated = token.keyword in _BEFORE_A_DATE
            elif token.keyword and token.keyword not in _SYNTAX and cls._opens(tokens, index):
                while index + 1 < len(tokens) and not tokens[index].is_operator(")"):
                    index += 1
            elif token.kind != "operator" and token.keyword not in _SYNTAX and not dated:
                found.append(token)
            index += 1
        return found

    @staticmethod
    def _opens(tokens: Sequence[JiraJqlToken], index: int) -> bool:
        return index + 1 < len(tokens) and tokens[index + 1].is_operator("(")
