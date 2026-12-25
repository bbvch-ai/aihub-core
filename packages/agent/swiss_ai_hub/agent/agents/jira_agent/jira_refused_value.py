import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue

_QUOTED = re.compile(r"'([^']+)'|\"([^\"]+)\"")
_FIELD_NOISE = re.compile(r"\s+|/s$")
_ONE_FIELD = [
    {"type", "issuetype"},
    {"status", "statuscategory"},
    {"component", "components"},
    {"fixversion", "fixversions"},
    {"parent", "epiclink"},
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
            named = [clause for clause in clauses if cls._names_the_field(problem, clause)]
            by_value = [
                cls(clause=clause, value=value, beside=clauses)
                for clause in clauses
                for value in cls._written_in(clause)
                if cls._names(problem, value)
            ]
            at_the_field = [refused for refused in by_value if refused.clause in named]
            found += at_the_field or by_value or [cls(clause=clause, beside=clauses) for clause in named]
        return found

    def is_lost_in(
        self,
        condition: Annotated[str, "The condition Jira accepted in the end"],
        extra: Annotated[Sequence[JiraExtraField], "The fields beside those every Jira has"] = (),
    ) -> bool:
        """Whether nothing took its place: another value of the field, so a spelling can be corrected, or the same
        value of another field. For a field Jira does not know, a field that was not there before is enough."""
        own = {self._folded(self.value)} if self.value else self._operands(self.clause)
        now = JiraCondition.read(condition).clauses
        before = {(clause.field, operand) for clause in self.beside for operand in self._operands(clause)}
        if any((clause.field, operand) not in before for clause in now for operand in self._operands(clause) & own):
            return False
        if not self.value and {clause.field for clause in now} - {clause.field for clause in self.beside}:
            return False
        return self._of_the_field(now, extra) <= self._of_the_field(self.beside, extra) - own

    @property
    def as_rejected(self) -> JiraRejectedValue:
        return JiraRejectedValue(
            field=self.clause.field,
            value=self.value,
            negated=self.clause.excludes,
            clause_values=self.clause.values,
        )

    def _of_the_field(self, clauses: Sequence[JiraConditionClause], extra: Sequence[JiraExtraField]) -> set[str]:
        own = next((field for field in extra if field.is_named_by(self.clause)), None)
        names = next((names for names in _ONE_FIELD if self.clause.field in names), {self.clause.field})
        same = [clause for clause in clauses if clause.field in names or (own is not None and own.is_named_by(clause))]
        return {operand for clause in same for operand in self._operands(clause)}

    @classmethod
    def _operands(cls, clause: JiraConditionClause) -> set[str]:
        empty = {"empty"} if clause.has("empty", "null") else set()
        return {cls._folded(value) for value in cls._written_in(clause)} | empty

    @staticmethod
    def _written_in(clause: JiraConditionClause) -> list[str]:
        return [*clause.values, *(function.name for function in clause.functions)]

    @classmethod
    def _names(cls, problem: str, value: str) -> bool:
        folded, value = cls._folded(problem), cls._folded(value)
        return any(f"{quote}{value}{end}" in folded for quote in "'\"" for end in (quote, f"(){quote}"))

    @staticmethod
    def _names_the_field(problem: str, clause: JiraConditionClause) -> bool:
        quoted = (single or double for single, double in _QUOTED.findall(problem))
        return clause.field in {_FIELD_NOISE.sub("", name.lower()) for name in quoted}

    @staticmethod
    def _folded(text: str) -> str:
        return " ".join(text.casefold().split())
