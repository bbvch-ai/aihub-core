from collections.abc import Mapping
from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_selection import JiraSprintSelection

_BY_STATE = {"opensprints": "a running sprint", "futuresprints": "a future sprint", "closedsprints": "a closed sprint"}


class JiraSprintsLeftOut:
    """What a condition such as `sprint != 71` leaves out beside that sprint. Jira finds only tickets that are in some
    sprint for it, so "all but Sprint 1" lacks every ticket that never was in one."""

    @classmethod
    def line(
        cls,
        condition: Annotated[str, "The whole condition, typed JQL included"],
        field: Annotated[JiraSprintField, "The sprint field"],
        names: Annotated[Mapping[str, str], "By id, the names of the sprints known"],
    ) -> str | None:
        """None too where an OR lets such tickets in after all."""
        read = JiraCondition.read(condition)
        named = [clause for clause in read.clauses if field.is_named_by(clause)]
        leaving = [clause for clause in named if cls._leaves_out(clause)]
        others = [clause for clause in named if not cls._leaves_out(clause)]
        if not leaving or JiraSprintSelection.stands_beside_another(read, field):
            return None
        plain = len(leaving) == 1 and all(clause.has("empty", "null") and not clause.excludes for clause in others)
        if JiraSprintSelection.is_a_choice(read, field) and not plain:
            return None
        gone = " or ".join(dict.fromkeys(name for clause in leaving for name in cls._sprints_of(clause, names)))
        if others:
            return f"Tickets that were also in {gone} are not included."
        return f"Tickets without a sprint are not included, nor tickets that were also in {gone}."

    @staticmethod
    def _leaves_out(clause: JiraConditionClause) -> bool:
        return clause.excludes and not clause.about_the_past and bool(clause.values or clause.functions)

    @staticmethod
    def _sprints_of(clause: JiraConditionClause, names: Mapping[str, str]) -> list[str]:
        return [
            *(_BY_STATE.get(function.name.lower(), f"{function.name}()") for function in clause.functions),
            *(
                names.get(
                    value,
                    f"the sprint with id {value}"
                    if value.isdecimal()
                    else f'a sprint whose name contains "{" ".join(value.split())}"',
                )
                for value in clause.values
            ),
        ]
