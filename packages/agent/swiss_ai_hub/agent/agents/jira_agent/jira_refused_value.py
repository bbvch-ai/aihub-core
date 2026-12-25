import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue

_WORDS = re.compile(r"[^\W_]+")
_IN_PARENTHESES_AT_THE_END = re.compile(r"\s*\([^()]*\)$")
_ONE_QUOTE = str.maketrans(dict.fromkeys('"«»‹›„“”‚‘’', "'"))
_EMPTY = "empty"
_ONE_FIELD = [
    {"type", "issuetype"},
    {"status", "statuscategory"},
    {"component", "components"},
    {"fixversion", "fixversions"},
    {"parent", "epiclink", "epic"},
]


class JiraRefusedValue(BaseModel):
    """A value, or a whole clause, that Jira refused in a condition a model wrote. The model may then write a condition
    Jira accepts by leaving it out, and the number would be one over other tickets than asked for.

    Read from what stands in quotes in Jira's problem and not from its words, which depend on the kind of value and on
    the language of the account."""

    model_config = ConfigDict(frozen=True)

    clause: Annotated[JiraConditionClause, Field(description="Where it stood.")]
    value: Annotated[str, Field(description="Empty when Jira named only the field.")] = ""
    beside: Annotated[list[JiraConditionClause], Field(description="Every clause of that condition, this one too.")]

    @classmethod
    def all_in(
        cls,
        condition: Annotated[str, "The condition Jira refused"],
        problems: Annotated[Sequence[str], "What Jira said about it"],
    ) -> list[Self]:
        clauses = JiraCondition.read(condition).clauses
        found = []
        for problem in problems:
            named = [clause for clause in clauses if cls._names(problem, clause.field, f"{clause.field}/s")]
            by_value = [
                cls(clause=clause, value=value, beside=clauses)
                for clause in clauses
                for value in cls._written_in(clause)
                if cls._names(problem, value, f"{value}()")
            ]
            at_the_field = [refused for refused in by_value if refused.clause in named]
            found += at_the_field or by_value or [cls(clause=clause, beside=clauses) for clause in named]
        return found

    def is_lost_in(
        self,
        condition: Annotated[str, "The condition Jira accepted in the end"],
        extra: Annotated[Sequence[JiraExtraField], "The fields beside those every Jira has"] = (),
    ) -> bool:
        """Whether nothing is left of the field and nothing took its place: the same value of another field, or, for a
        field Jira does not know, a field that was not there before."""
        now = JiraCondition.read(condition).clauses
        if any(self._is_of_the_field(clause, extra) for clause in now):
            return False
        own = {self._folded(self.value)} if self.value else self._operands(self.clause)
        if any(operand in own for clause in now for operand in self._new_in(clause)):
            return False
        return bool(self.value) or {clause.field for clause in now} <= {clause.field for clause in self.beside}

    def is_kept_in(
        self,
        condition: Annotated[str, "The condition Jira accepted in the end"],
        extra: Annotated[Sequence[JiraExtraField], "The fields beside those every Jira has"] = (),
    ) -> bool:
        """Whether it only got another spelling, operator or field: "Sprint 9" is kept in "ENG Sprint 9", not in
        "Sprint 90". EMPTY says nothing about another field."""
        own = {self.value} if self.value else self._operands(self.clause)
        texts = {self._words(form) for text in own for form in (text, _IN_PARENTHESES_AT_THE_END.sub("", text))}
        for clause in JiraCondition.read(condition).clauses:
            same = self._is_of_the_field(clause, extra)
            for operand in self._operands(clause) if same else self._new_in(clause) - {_EMPTY}:
                if any(text in self._words(operand) for text in texts):
                    return True
        return False

    @property
    def as_rejected(self) -> JiraRejectedValue:
        return JiraRejectedValue(
            field=self.clause.field,
            value=self.value,
            negated=self.clause.excludes,
            clause_values=self.clause.values,
        )

    def _is_of_the_field(self, clause: JiraConditionClause, extra: Sequence[JiraExtraField]) -> bool:
        own = next((field for field in extra if field.is_named_by(self.clause)), None)
        names = next((names for names in _ONE_FIELD if self.clause.field in names), {self.clause.field})
        return clause.field in names or (own is not None and own.is_named_by(clause))

    def _new_in(self, clause: JiraConditionClause) -> set[str]:
        """The values that did not stand at this field before."""
        return self._operands(clause).difference(
            *(self._operands(earlier) for earlier in self.beside if earlier.field == clause.field)
        )

    @classmethod
    def _operands(cls, clause: JiraConditionClause) -> set[str]:
        empty = {_EMPTY} if clause.has("empty", "null") else set()
        return {cls._folded(value) for value in cls._written_in(clause)} | empty

    @staticmethod
    def _written_in(clause: JiraConditionClause) -> list[str]:
        return [*clause.values, *(function.name for function in clause.functions)]

    @classmethod
    def _names(cls, problem: str, *texts: str) -> bool:
        """Whether one of them stands in quotes of any kind."""
        said = cls._squeezed(problem)
        return any(f"'{cls._squeezed(text)}'" in said for text in texts)

    @staticmethod
    def _squeezed(text: str) -> str:
        """Without spaces: a clause has its field so, and French puts some inside the quotes."""
        return "".join(text.casefold().translate(_ONE_QUOTE).split())

    @staticmethod
    def _folded(text: str) -> str:
        return " ".join(text.casefold().split())

    @staticmethod
    def _words(text: str) -> str:
        """With a space on each side, so that only whole words are found in it."""
        return f" {' '.join(_WORDS.findall(text.casefold()))} "
