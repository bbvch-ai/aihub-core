from collections.abc import Iterable
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName


class JiraKnownValues(BaseModel):
    """The values Jira has, whether or not a ticket has them: only for these is "0 tickets" a true answer rather
    than a misspelt name."""

    MOST_NAMED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    issue_types: Annotated[dict[str, list[str]], Field(description="The issue types by project key.")]
    versions: Annotated[list[str], Field(description="The versions of the permitted projects.")]
    statuses: Annotated[list[JiraStatus], Field(description="Jira's status list; one name can occur twice.")]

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
        asked: Annotated[Iterable[str | None], "Statuses asked for elsewhere, by share_of or change"],
        one_side: Annotated[bool, "Whether the profile refuses to count by open_or_done"] = False,
    ) -> str | None:
        """A sentence for a result that is about "Done" on a Jira where tickets are also finished as "Closed": without
        it these tickets would silently count as open. None when nothing is missing."""
        finished = {status.id: status.name for status in self.statuses if status.done}
        every = set(finished.values())
        asked_for = [{name for name in every if name.casefold() == status.casefold()} for status in asked if status]
        partly = [
            names for names in (self._finished_selected(condition, finished), *asked_for) if names and names != every
        ]
        covered = set().union(*partly)
        others = sorted(every - covered)
        if not covered or not others:
            return None
        more = f" and {len(others) - self.MOST_NAMED} more" if len(others) > self.MOST_NAMED else ""
        advice = "" if one_side else " For all of them, ask for finished tickets (open_or_done=done)."
        return (
            f"Of the finished statuses, this covers only {' and '.join(sorted(covered))}. Other finished "
            f"statuses in Jira: {', '.join(others[: self.MOST_NAMED])}{more}.{advice}"
        )

    def _finished_selected(self, condition: str, finished: dict[str, str]) -> set[str]:
        """The finished statuses a condition selects, if it names one of them. `statusCategory = Done` beside it covers
        them all."""
        read = JiraCondition.read(condition)
        names = {text.casefold() for status in finished.items() for text in status}
        if not any(
            clause.field == "status"
            and not clause.excludes
            and not clause.about_the_past
            and not names.isdisjoint(value.casefold() for value in clause.values)
            for clause in read.clauses
        ):
            return set()
        return {
            finished[status_id] for status_id in read.statuses_allowed(self.statuses) or () if status_id in finished
        }
