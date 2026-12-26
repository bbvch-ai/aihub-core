from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken


class JiraCondition(BaseModel):
    """A JQL condition as Jira joins it, so that a NOT before a parenthesis reaches everything inside. It is read to
    find out what a condition asks for, never to change it."""

    model_config = ConfigDict(frozen=True)

    clause: Annotated[JiraConditionClause | None, Field(description="A single clause; None for a group.")] = None
    alternatives: Annotated[
        list[list["JiraCondition"]], Field(description="The parts of a group: joined by OR, and by AND in each.")
    ] = []
    negated: Annotated[bool, Field(description="Whether a NOT stands before it.")] = False

    @classmethod
    def read(cls, condition: Annotated[str, "A JQL condition"]) -> Self:
        tokens = JiraJqlToken.scan(condition)
        groups: list[tuple[bool, list[list[Self]]]] = [(False, [[]])]
        index, negated = 0, False
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if token.join == "not":
                negated = not negated
                continue
            if token.is_operator("("):
                groups.append((negated, [[]]))
            elif token.is_operator(")") and len(groups) > 1:
                closed = cls._group(*groups.pop())
                groups[-1][1][-1].append(closed)
            elif token.join == "or":
                groups[-1][1].append([])
            elif token.join is None and token.kind != "operator":
                clause, index = JiraConditionClause.at(tokens, index - 1)
                groups[-1][1][-1].append(cls(clause=clause, negated=negated))
            negated = False
        while len(groups) > 1:
            closed = cls._group(*groups.pop())
            groups[-1][1][-1].append(closed)
        return cls._group(*groups[0])

    @staticmethod
    def joined(*conditions: Annotated[str, "Conditions that must all hold; empty ones are left out"]) -> str:
        """By AND; a single one stays character for character."""
        given = [condition for condition in conditions if condition.strip()]
        return given[0] if len(given) == 1 else " AND ".join(f"({condition})" for condition in given)

    @property
    def required(self) -> list[Self]:
        """The parts that every ticket must match."""
        if len(self.alternatives) != 1 or self.negated:
            return [self]
        return [inner for part in self.alternatives[0] for inner in part.required]

    @property
    def clauses(self) -> list[JiraConditionClause]:
        """Every clause, each with the NOTs around it."""
        return self._clauses(under_not=False)

    def statuses_allowed(self, statuses: Annotated[Sequence[JiraStatus], "Jira's status list"]) -> set[str] | None:
        """The ids of the statuses the condition selects by today; None when it says nothing plain about them. What
        it asks of other fields is left aside, also beside an OR."""
        if self.clause is not None:
            chosen = self.clause.statuses_named(statuses)
        else:
            stated = [
                set.intersection(*named)
                for parts in self.alternatives
                if (named := [found for part in parts if (found := part.statuses_allowed(statuses)) is not None])
            ]
            chosen = set.union(*stated) if stated else None
        if chosen is None or not self.negated:
            return chosen
        return {status.id for status in statuses} - chosen

    @classmethod
    def _group(cls, negated: bool, alternatives: list[list[Self]]) -> Self:
        """A parenthesis around a single part is no level of its own, so many of them stay readable."""
        filled = [parts for parts in alternatives if parts]
        if len(filled) == 1 and len(filled[0]) == 1:
            part = filled[0][0]
            return part.model_copy(update={"negated": part.negated != negated})
        return cls(alternatives=filled, negated=negated)

    def _clauses(self, under_not: bool) -> list[JiraConditionClause]:
        under_not = under_not != self.negated
        if self.clause is not None:
            return [self.clause.model_copy(update={"under_not": under_not})]
        return [clause for parts in self.alternatives for part in parts for clause in part._clauses(under_not)]
