from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraSprint

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField

_STATES = {"opensprints": "active", "futuresprints": "future", "closedsprints": "closed"}


class JiraSprintSelection(BaseModel):
    """Which sprints a condition asks for. Jira keeps every sprint a ticket was ever in, so among the tickets of the
    running sprint older ones turn up that nobody asked for."""

    model_config = ConfigDict(frozen=True)

    states: Annotated[frozenset[str], Field(description="From functions such as openSprints().")]
    names: Annotated[frozenset[str], Field(description="Names and ids, in small letters.")]

    @classmethod
    def of(
        cls,
        condition: Annotated[str, "A JQL condition"],
        field: Annotated[JiraExtraField, "The sprint field"],
    ) -> Self | None:
        """None when the condition does not say it plainly: it names no sprint, leaves some out as the backlog does, or
        lets tickets in for another reason, as in `sprint = "A" OR type = Bug`."""
        read = JiraCondition.read(condition)
        clauses = [clause for clause in read.clauses if field.is_named_by(clause)]
        if not clauses or not all(map(cls._is_plain, clauses)) or cls._stands_beside_another(read, field):
            return None
        functions = [function.name.lower() for clause in clauses for function in clause.functions]
        return cls(
            states=frozenset(_STATES[name] for name in functions),
            names=frozenset(value.casefold() for clause in clauses for value in clause.values),
        )

    def holds(self, sprint: Annotated[JiraSprint, "A sprint of a ticket"]) -> bool:
        return sprint.state in self.states or not self.names.isdisjoint({sprint.name.casefold(), str(sprint.id)})

    @staticmethod
    def _is_plain(clause: JiraConditionClause) -> bool:
        functions = {function.name.lower() for function in clause.functions}
        unclear = clause.excludes or clause.about_the_past or clause.has("empty", "null")
        return not unclear and functions <= _STATES.keys() and bool(functions or clause.values)

    @classmethod
    def _stands_beside_another(cls, part: JiraCondition, field: JiraExtraField) -> bool:
        if part.clause is not None:
            return False
        named = [field.is_named_by(clause) for clause in part.clauses]
        if len(part.alternatives) > 1 and any(named) and not all(named):
            return True
        return any(cls._stands_beside_another(inner, field) for parts in part.alternatives for inner in parts)
