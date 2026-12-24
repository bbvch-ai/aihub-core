from collections import Counter
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter


class JiraDoneCount(BaseModel):
    """How many tickets are done today, and whether that says anything beside the condition that selected them."""

    NO_SHARES: ClassVar[str] = "The condition already selects by status, so these are not shares of all tickets."
    NO_SHARES_IN_PROFILE: ClassVar[str] = (
        "The fixed filter of this profile already selects by status, so these are not shares of all tickets."
    )

    model_config = ConfigDict(frozen=True)

    done: Annotated[int, Field(description="Tickets whose status is of the category done.")]
    open: Annotated[int, Field(description="Tickets with another category.")]
    unknown: Annotated[int, Field(description="Tickets whose status has no category.")]
    selected_by_status: Annotated[bool, Field(description="Whether the condition names a status or status category.")]
    profile: Annotated[JiraProfileFilter, Field(description="The profile's fixed filter.")]

    @classmethod
    def of(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets to count, with their status loaded"],
        condition: Annotated[str, "The condition that selected them"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> Self:
        return cls.of_statuses([ticket.status for ticket in tickets], condition, profile)

    @classmethod
    def of_statuses(
        cls,
        statuses: Annotated[Sequence[JiraStatus | None], "The status of each ticket"],
        condition: Annotated[str, "The condition that selected them"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> Self:
        sides = Counter(status.done if status else None for status in statuses)
        return cls(
            done=sides[True],
            open=sides[False],
            unknown=sides[None],
            selected_by_status=JiraFieldName.selects_by_status(condition),
            profile=profile,
        )

    @property
    def total(self) -> int:
        return self.done + self.open + self.unknown

    @property
    def only_repeats_the_condition(self) -> bool:
        """`status != Done` with only open tickets. With "Closed" beside "Done" there are both, and it does not."""
        return self.selected_by_status and self.total in (self.done, self.open)

    @property
    def _no_shares(self) -> str | None:
        """The user does not see the profile's filter, so it is named even when all tickets are on one side."""
        if self.selected_by_status:
            return self.NO_SHARES
        return self.NO_SHARES_IN_PROFILE if self.profile.selects_by_status else None

    @property
    def line(self) -> str | None:
        """None when there is nothing to say. Where the profile sees one side only, a sentence and no number."""
        if self.total and self.profile.side:
            return self.profile.no_share_of_done
        if not self.total or self.only_repeats_the_condition:
            return None
        if self._no_shares:
            return f"Done: {self.done}. Not done: {self.open}.{self._status_unknown} {self._no_shares}"
        return (
            f"Done: {JiraNumberText.share(self.done, self.total)}. "
            f"Not done: {self.open} ({JiraNumberText.percent(self.open, self.total)}).{self._status_unknown}"
        )

    @property
    def today(self) -> str | None:
        """The same beside a change of the past: a ticket closed and reopened is not done today."""
        if self.total and self.profile.side:
            return self.profile.no_share_of_done
        if not self.total or self.only_repeats_the_condition:
            return None
        unknown = f", {self.unknown} {self._have(self.unknown)} an unknown status" if self.unknown else ""
        are_done, are_open = self._are(self.done), self._are(self.open)
        sentence = f"Today {self.done} of them {are_done} done and {self.open} {are_open} not{unknown}."
        return f"{sentence} {self._no_shares}" if self._no_shares else sentence

    @property
    def is_settled(self) -> bool:
        """Then the tickets of an epic or a sprint are not all of its tickets."""
        return self.selected_by_status or self.profile.settles_done

    @property
    def of_row(self) -> str:
        """`8 tickets, 5 done, 3 not done`, for an epic or a sprint; without percentages, which stand nowhere else in a
        list."""
        if self.is_settled:
            return JiraNumberText.tickets(self.total)
        unknown = f", {self.unknown} with an unknown status" if self.unknown else ""
        return f"{JiraNumberText.tickets(self.total)}, {self.done} done, {self.open} not done{unknown}"

    @property
    def _status_unknown(self) -> str:
        return f" Status unknown: {self.unknown}." if self.unknown else ""

    @staticmethod
    def _are(number: int) -> str:
        return "is" if number == 1 else "are"

    @staticmethod
    def _have(number: int) -> str:
        return "has" if number == 1 else "have"
