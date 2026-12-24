from collections.abc import Sequence
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraSearchSession, JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_statuses_left import JiraStatusesLeft
from swiss_ai_hub.agent.context.run.run_context import RunContext

_HIDDEN_TODAY = {
    "finished": "tickets that are open today, such as those closed and opened again,",
    "open": "tickets that are done today",
    "resolved": "tickets that are unresolved today",
    "unresolved": "tickets that are resolved today",
}


class JiraProfileFilter(BaseModel):
    """The profile's fixed filter, which the user neither wrote nor sees, and what it does to numbers. One that leaves
    only finished tickets makes "how many are done" a question without an answer: "all of them" is true and misleads."""

    KEY: ClassVar[str] = "jira_agent:profile_filter"

    model_config = ConfigDict(frozen=True)

    text: Annotated[str, Field(description="The JQL condition, empty without one.")] = ""
    side: Annotated[
        Literal["finished", "open", "resolved", "unresolved"] | None,
        Field(description="The only tickets it leaves; None when both sides are there, or it cannot be told."),
    ] = None
    only_status: Annotated[
        str | None, Field(description="The status every ticket has, if the filter leaves a single one of its side.")
    ] = None

    @classmethod
    def of(
        cls,
        text: Annotated[str, "The profile's mandatory filter"],
        statuses: Annotated[Sequence[JiraStatus], "Jira's status list"],
    ) -> Self:
        """A status without a category does not make open tickets unclear: none of them is finished."""
        left = JiraStatusesLeft.by(JiraCondition.read(text), statuses)
        there = [status for status in statuses if left.statuses is not None and status.id in left.statuses]
        sides = {status.done for status in there}
        if sides == {True} or False in sides and True not in sides:
            names = {status.name.casefold(): status.name for status in there}
            only_status = next(iter(names.values())) if len(names) == 1 else None
            return cls(text=text, side="finished" if True in sides else "open", only_status=only_status)
        by_resolution = {True: "resolved", False: "unresolved", None: None}[left.resolved]
        return cls(text=text, side=by_resolution)

    @classmethod
    async def read(
        cls,
        text: Annotated[str, "The profile's mandatory filter"],
        session: Annotated[JiraSearchSession, "Asked for its statuses only when the filter names one"],
    ) -> Self:
        return cls.of(text, await session.statuses() if JiraFieldName.selects_by_status(text) else [])

    @classmethod
    async def load(cls, run_context: Annotated[RunContext, "The run's context"]) -> Self:
        return cls.model_validate(await run_context.get(cls.KEY))

    async def keep(self, run_context: Annotated[RunContext, "The run's context"]) -> None:
        await run_context.set(self.KEY, self.model_dump(mode="json"))

    @property
    def selects_by_status(self) -> bool:
        return JiraFieldName.selects_by_status(self.text)

    @property
    def settles_done(self) -> bool:
        """Then no number of done tickets says how far anything is."""
        return self.selects_by_status or self.side is not None

    def done_is_settled_by(self, condition: Annotated[str, "The condition that selects the tickets"]) -> str | None:
        """The beginning of a sentence on why a number is not the progress of a thing; None when it is."""
        if JiraFieldName.selects_by_status(condition):
            return "The condition selects by status"
        if self.settles_done:
            by = "status" if self.selects_by_status else "resolution"
            return f"The fixed filter of this profile selects by {by}"
        return None

    @property
    def no_share_of_done(self) -> str | None:
        if self.side is None:
            return None
        return f"Only {self.side} tickets are visible to this profile, so no share of done can be given."

    @property
    def missing_beside_a_change(self) -> str | None:
        """The filter looks at today, a change at the past: a profile for finished tickets cannot see one that was
        closed and reopened."""
        if not self.settles_done:
            return None
        hidden = _HIDDEN_TODAY.get(self.side or "", "other tickets with such a change")
        return f"This profile only sees tickets that match its fixed filter today, so {hidden} can be missing."

    def note(self, t: Annotated[LocaleHandler, "Translations in the run's language"]) -> str | None:
        """What the user must know below every answer about this profile's tickets."""
        return t(f"agent.jira_agent.messages.sees_only_{self.side}") if self.side else None
