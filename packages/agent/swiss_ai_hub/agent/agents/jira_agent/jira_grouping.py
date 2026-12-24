from collections import Counter
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName


class JiraGrouping(BaseModel):
    """The values of one field in each ticket. Tickets without a value are counted apart from the values: shown among
    them, "(none)" was named as the release with the highest share."""

    MOST_ROWS: ClassVar[int] = 100

    model_config = ConfigDict(frozen=True)

    field: Annotated[JiraFieldName, Field(description="The field.")]
    values: Annotated[list[list[str]], Field(description="The values of each ticket, in the order of the tickets.")]
    leaves_out: Annotated[bool, Field(description="Whether some values were left out as asked.")] = False

    @classmethod
    def of(
        cls,
        field: Annotated[JiraFieldName, "The field to group by"],
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, with the field loaded"],
        request: Annotated[JiraCountRequest, "Which values to leave out"],
    ) -> Self:
        values = [[value for value in found if not request.leaves_out(value)] for found in field.values_of(tickets)]
        return cls(field=field, values=values, leaves_out=bool(request.leave_out))

    @property
    def counts(self) -> Counter[str]:
        """A ticket with several values counts in each."""
        return Counter(value for found in self.values for value in found)

    @property
    def without(self) -> int:
        return sum(not found for found in self.values)

    @property
    def without_words(self) -> str:
        """`Without a fix version`."""
        return f"Without {self.field.missing}{' other than those left out' if self.leaves_out else ''}"

    @property
    def missing_column(self) -> str:
        """`no fix version`, for the last row or column of a table."""
        return f"no {self.field.missing.split(' ', 1)[1]}"

    @property
    def several_values(self) -> str | None:
        """How the numbers per value add up, for a field or a change of which a ticket can have several."""
        numbers = [len(found) for found in self.values]
        if self.field.plural:
            several = sum(number > 1 for number in numbers)
            return (
                f"Tickets by how many {self.field.plural} they have: none {numbers.count(0)}, exactly one "
                f"{numbers.count(1)}, two or more {several}. A ticket with several counts under each."
            )
        if self.field is JiraFieldName.CHANGED_BY and any(number > 1 for number in numbers):
            return "A ticket changed by several people counts under each."
        return None
