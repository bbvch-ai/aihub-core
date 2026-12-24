from collections.abc import Iterable
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName


class JiraKnownValues(BaseModel):
    """The values Jira has, whether or not a ticket has them: only for these is "0 tickets" a true answer rather
    than a misspelt name."""

    MOST_NAMED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    issue_types: Annotated[dict[str, list[str]], Field(description="The issue types by project key.")] = {}
    versions: Annotated[list[str], Field(description="The versions of the permitted projects.")] = []
    statuses: Annotated[list[JiraStatus], Field(description="Jira's status list; one name can occur twice.")] = []

    def names(self, field: Annotated[JiraFieldName, "The field"]) -> list[str]:
        """Empty for a field whose values nobody lists."""
        match field:
            case JiraFieldName.TYPE:
                return list(dict.fromkeys(name for names in self.issue_types.values() for name in names))
            case JiraFieldName.FIX_VERSION:
                return list(dict.fromkeys(self.versions))
            case JiraFieldName.STATUS:
                return list(dict.fromkeys(status.name for status in self.statuses))
            case JiraFieldName.OPEN_OR_DONE:
                return ["open", "done"]
            case _:
                return []

    def other_finished_statuses(
        self,
        condition: Annotated[str, "The condition the tickets are selected by"],
        asked: Annotated[Iterable[str | None], "Statuses asked for elsewhere, by share_of or change"] = (),
    ) -> str | None:
        """A sentence for a result that is about "Done" on a Jira where tickets are also finished as "Closed": without
        it these tickets would silently count as open. None when nothing is missing."""
        named = {value.casefold() for value in [*self._selected_statuses(condition), *asked] if value}
        finished = {status.name for status in self.statuses if status.done}
        wanted = {
            status.name for status in self.statuses if status.done and {status.name.casefold(), status.id} & named
        }
        others = sorted(finished - wanted)
        if not wanted or not others:
            return None
        more = f" and {len(others) - self.MOST_NAMED} more" if len(others) > self.MOST_NAMED else ""
        return (
            f"This is only the status {' and '.join(sorted(wanted))}. Other finished statuses in Jira: "
            f"{', '.join(others[: self.MOST_NAMED])}{more}. For all of them, ask for finished tickets "
            "(open_or_done=done)."
        )

    @staticmethod
    def _selected_statuses(condition: str) -> list[str]:
        return [
            value
            for clause in JiraConditionClause.read(condition)
            if clause.field == "status" and not clause.excludes and not clause.about_the_past
            for value in clause.values
        ]
