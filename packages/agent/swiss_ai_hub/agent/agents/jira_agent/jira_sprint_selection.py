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
    ids: Annotated[frozenset[int], Field(description="A number always stands for an id, never for a part of a name.")]
    texts: Annotated[
        frozenset[str], Field(description="Names in small letters. Jira finds every sprint whose name contains one.")
    ]

    @classmethod
    def of(
        cls,
        condition: Annotated[str, "A JQL condition"],
        field: Annotated[JiraExtraField, "The sprint field"],
    ) -> Self | None:
        """None when the condition does not say it plainly: it names no sprint, only leaves some out as the backlog
        does, or lets tickets in for another reason, as in `sprint = "A" OR type = Bug`. In `sprint in openSprints() AND
        sprint != 71` the first clause decides, as every ticket must match it."""
        read = JiraCondition.read(condition)
        named = [clause for clause in read.clauses if field.is_named_by(clause)]
        clauses = [clause for clause in named if cls._is_plain(clause)]
        beside = [clause for clause in named if clause not in clauses]
        if not clauses or any(clause.about_the_past or not clause.excludes for clause in beside):
            return None
        if cls.stands_beside_another(read, field) or (beside and cls.is_a_choice(read, field)):
            return None
        functions = [function.name.lower() for clause in clauses for function in clause.functions]
        values = [value for clause in clauses for value in clause.values]
        return cls(
            states=frozenset(_STATES[name] for name in functions),
            ids=frozenset(int(value) for value in values if value.isdecimal()),
            texts=frozenset(cls.one_spaced(value) for value in values if not value.isdecimal()),
        )

    def holds(self, sprint: Annotated[JiraSprint, "A sprint of a ticket"]) -> bool:
        name = self.one_spaced(sprint.name)
        return sprint.state in self.states or sprint.id in self.ids or any(text in name for text in self.texts)

    @staticmethod
    def one_spaced(name: Annotated[str, "The name of a sprint, or a part of it"]) -> str:
        """In small letters; Jira may find a sprint whose name is written with other spaces."""
        return " ".join(name.casefold().split())

    @staticmethod
    def _is_plain(clause: JiraConditionClause) -> bool:
        functions = {function.name.lower() for function in clause.functions}
        unclear = clause.excludes or clause.about_the_past or clause.has("empty", "null")
        return not unclear and functions <= _STATES.keys() and bool(functions or clause.values)

    @classmethod
    def is_a_choice(
        cls,
        part: Annotated[JiraCondition, "The condition or a part of it"],
        field: Annotated[JiraExtraField, "The sprint field"],
    ) -> bool:
        """Whether a sprint is named within an OR."""
        if part.clause is not None:
            return False
        if len(part.alternatives) > 1 and any(field.is_named_by(clause) for clause in part.clauses):
            return True
        return any(cls.is_a_choice(inner, field) for parts in part.alternatives for inner in parts)

    @classmethod
    def stands_beside_another(
        cls,
        part: Annotated[JiraCondition, "The condition or a part of it"],
        field: Annotated[JiraExtraField, "The sprint field"],
    ) -> bool:
        """Whether another field in the same OR lets tickets in for another reason."""
        if part.clause is not None:
            return False
        named = [field.is_named_by(clause) for clause in part.clauses]
        if len(part.alternatives) > 1 and any(named) and not all(named):
            return True
        return any(cls.stands_beside_another(inner, field) for parts in part.alternatives for inner in parts)
