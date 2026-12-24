from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraJql, JiraPerson, JiraTicketOverview

PersonField = Literal["assignee", "reporter"]


class JiraChosenPerson(BaseModel):
    """One of the people a name means, as assignee or reporter."""

    model_config = ConfigDict(frozen=True)

    field: Annotated[PersonField, Field(description="What the person is to the tickets.")]
    person: Annotated[JiraPerson, Field(description="Who.")]
    label: Annotated[str, Field(description="What to call them, two people of one name told apart.")]
    in_query: Annotated[
        bool, Field(description="Whether Jira takes the person in a query; it refuses an id it no longer knows.")
    ]

    @property
    def title(self) -> str:
        return f"{self.field} {self.label}"

    @property
    def clause(self) -> str:
        """Empty when the tickets can only be chosen after loading."""
        return f"{self.field} in ({JiraJql.string_literal(self.person.id)})" if self.in_query else ""

    def tickets_among(
        self, tickets: Annotated[Sequence[JiraTicketOverview], "Tickets with the field loaded"]
    ) -> list[JiraTicketOverview]:
        found = ((ticket, getattr(ticket, self.field)) for ticket in tickets)
        return [ticket for ticket, person in found if person is not None and person.id == self.person.id]
