from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText


class JiraDoneCount(BaseModel):
    """How many tickets are done today. Always both numbers and never a percentage: among tickets selected by their
    status it would be read as the progress of a release."""

    model_config = ConfigDict(frozen=True)

    done: Annotated[int, Field(description="Tickets whose status is of the category done.")]
    open: Annotated[int, Field(description="Tickets with another category.")]
    unknown: Annotated[int, Field(description="Tickets whose status has no category.")]

    @classmethod
    def of(
        cls, statuses: Annotated[Sequence[JiraStatus | JiraTicketOverview | None], "The tickets, or their statuses"]
    ) -> Self:
        sides = Counter(status.done if status else None for status in statuses)
        return cls(done=sides[True], open=sides[False], unknown=sides[None])

    @property
    def text(self) -> str:
        """`12 done, 30 not done`"""
        unknown = f", {self.unknown} with an unknown status" if self.unknown else ""
        return f"{self.done} done, {self.open} not done{unknown}"

    @property
    def of_row(self) -> str:
        """`42 tickets, 12 done, 30 not done`, for an epic or a sprint."""
        return f"{JiraNumberText.tickets(self.done + self.open + self.unknown)}, {self.text}"
