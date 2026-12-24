from collections.abc import Sequence
from functools import reduce
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause

_RESOLVED_ON = ("resolved", "resolutiondate")


class JiraStatusesLeft(BaseModel):
    """What a condition surely says about the status and the resolution of every ticket it selects. Where Jira's meaning
    is not plain it says nothing: a wrong guess would hide or invent finished tickets."""

    model_config = ConfigDict(frozen=True)

    statuses: Annotated[frozenset[str] | None, Field(description="The ids of the only statuses left; None for any.")]
    resolved: Annotated[bool | None, Field(description="Whether all have a resolution, or none has; None for both.")]

    @classmethod
    def by(
        cls,
        condition: Annotated[JiraCondition, "The condition or a part of it"],
        statuses: Annotated[Sequence[JiraStatus], "Jira's status list"],
        under_not: Annotated[bool, "Whether the NOTs around the part turn it round"] = False,
    ) -> Self:
        """A NOT in front of a group turns its AND into an OR of what is no longer meant, and the other way round."""
        turned = under_not != condition.negated
        if condition.clause is not None:
            return cls._of_clause(condition.clause, statuses, turned)
        inner, outer = (cls._either, cls._both) if turned else (cls._both, cls._either)
        parts = [
            reduce(inner, (cls.by(part, statuses, turned) for part in alternative))
            for alternative in condition.alternatives
        ]
        return reduce(outer, parts) if parts else cls._any()

    def among(self, statuses: Annotated[Sequence[JiraStatus], "Jira's status list"]) -> list[JiraStatus]:
        """The statuses left, none when the condition says nothing about them."""
        return [status for status in statuses if self.statuses is not None and status.id in self.statuses]

    def sides(
        self, statuses: Annotated[Sequence[JiraStatus], "Jira's status list"]
    ) -> list[Literal["finished", "open", "resolved", "unresolved"]]:
        """What all tickets surely are, by the status first. A status without a category does not make open tickets
        unclear: none of them is finished."""
        done = {status.done for status in self.among(statuses)}
        by_status = ["finished"] if done == {True} else ["open"] if False in done and True not in done else []
        by_resolution = {True: ["resolved"], False: ["unresolved"], None: []}[self.resolved]
        return [*by_status, *by_resolution]

    @classmethod
    def _any(cls) -> Self:
        return cls(statuses=None, resolved=None)

    def _both(self, other: Self) -> Self:
        named = [part.statuses for part in (self, other) if part.statuses is not None]
        says = {part.resolved for part in (self, other)} - {None}
        return type(self)(
            statuses=frozenset.intersection(*named) if named else None, resolved=says.pop() if len(says) == 1 else None
        )

    def _either(self, other: Self) -> Self:
        unclear = self.statuses is None or other.statuses is None
        return type(self)(
            statuses=None if unclear else self.statuses | other.statuses,
            resolved=self.resolved if self.resolved == other.resolved else None,
        )

    @classmethod
    def _of_clause(cls, clause: JiraConditionClause, statuses: Sequence[JiraStatus], under_not: bool) -> Self:
        if clause.about_the_past:
            return cls._any()
        if clause.field in ("status", "statuscategory"):
            return cls(statuses=cls._named(clause, statuses, under_not), resolved=None)
        if clause.field == "resolution":
            return cls(statuses=None, resolved=cls._by_resolution(clause, under_not))
        if clause.field in _RESOLVED_ON:
            return cls(statuses=None, resolved=cls._by_date(clause, under_not))
        return cls._any()

    @staticmethod
    def _named(clause: JiraConditionClause, statuses: Sequence[JiraStatus], under_not: bool) -> frozenset[str] | None:
        """None too when a value is no status of the list: what it means is then not known."""
        if clause.functions or not clause.values:
            return None
        chosen: set[str] = set()
        for value in clause.values:
            known = {status.id for status in statuses if value.casefold() in clause.names_of(status)}
            if not known:
                return None
            chosen |= known
        excludes = clause.model_copy(update={"under_not": under_not}).excludes
        return frozenset({status.id for status in statuses} - chosen if excludes else chosen)

    @staticmethod
    def _by_resolution(clause: JiraConditionClause, under_not: bool) -> bool | None:
        """`resolution != Fixed` says nothing: Jira leaves out unresolved tickets there, which nobody expects."""
        if clause.functions:
            return None
        values = {value.casefold() for value in clause.values}
        unresolved = clause.has("empty", "null") or "unresolved" in values
        others = bool(values - {"unresolved"})
        if clause.model_copy(update={"under_not": under_not}).excludes:
            return True if unresolved else None
        if unresolved == others or (others and under_not):
            return None
        return others

    @staticmethod
    def _by_date(clause: JiraConditionClause, under_not: bool) -> bool | None:
        """Only a resolved ticket has the date, whatever it is compared with."""
        excludes = clause.model_copy(update={"under_not": under_not}).excludes
        if clause.has("empty", "null"):
            return excludes
        return None if excludes or under_not else True
