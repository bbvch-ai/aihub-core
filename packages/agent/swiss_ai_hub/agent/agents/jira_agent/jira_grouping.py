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
    MOST_MIXED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    field: Annotated[JiraFieldName, Field(description="The field.")]
    values: Annotated[list[list[str]], Field(description="The values of each ticket, in the order of the tickets.")]
    leaves_out: Annotated[bool, Field(description="Whether some values were left out as asked.")] = False
    projects_of_value: Annotated[
        dict[str, list[str]], Field(description="Values whose tickets are in several projects, told only for versions.")
    ] = {}

    @classmethod
    def of(
        cls,
        field: Annotated[JiraFieldName, "The field to group by"],
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, with the field loaded"],
        request: Annotated[JiraCountRequest, "Which values to leave out"],
    ) -> Self:
        values = [[value for value in found if not request.leaves_out(value)] for found in field.values_of(tickets)]
        return cls(
            field=field,
            values=values,
            leaves_out=bool(request.leave_out),
            projects_of_value=cls._shared(tickets, values) if cls._may_mix_versions(field, request) else {},
        )

    @property
    def remarks(self) -> list[str]:
        """What to know about the numbers per value."""
        return [line for line in (self._several_values, self._mixed_versions, self._not_with_the_epic) if line]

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
    def _several_values(self) -> str | None:
        """How the numbers per value add up, for a field or a change of which a ticket can have several."""
        numbers = [len(found) for found in self.values]
        if self.field.plural:
            several = sum(number > 1 for number in numbers)
            other = ", other than those left out" if self.leaves_out else ""
            return (
                f"Tickets by how many {self.field.plural} they have{other}: none {numbers.count(0)}, exactly one "
                f"{numbers.count(1)}, two or more {several}. A ticket with several counts under each."
            )
        if self.field is JiraFieldName.CHANGED_BY and any(number > 1 for number in numbers):
            return "A ticket changed by several people counts under each."
        return None

    @property
    def _mixed_versions(self) -> str | None:
        """Two projects can each have a version 1.0, which are two releases to the user."""
        if not self.projects_of_value:
            return None
        shown = list(self.projects_of_value.items())[: self.MOST_MIXED]
        hidden = len(self.projects_of_value) - len(shown)
        named = ", ".join(f"{version} ({', '.join(projects)})" for version, projects in shown)
        return (
            f"Versions of one name in several projects, counted together here: {named}"
            f"{f' and {hidden} more' if hidden else ''}. Group by project too to tell them apart."
        )

    @property
    def _not_with_the_epic(self) -> str | None:
        """Jira names the epic only as the parent of a story or task, not for the sub-tasks below it."""
        if self.field is not JiraFieldName.EPIC:
            return None
        return "Sub-tasks, and tickets of projects this assistant cannot read, are not counted with the epic."

    @staticmethod
    def _may_mix_versions(field: JiraFieldName, request: JiraCountRequest) -> bool:
        return field is JiraFieldName.FIX_VERSION and JiraFieldName.PROJECT not in request.groups

    @staticmethod
    def _shared(tickets: Sequence[JiraTicketOverview], values: list[list[str]]) -> dict[str, list[str]]:
        projects: dict[str, set[str]] = {}
        for ticket, found in zip(tickets, values, strict=True):
            for value in found:
                projects.setdefault(value, set()).add(ticket.project)
        return {value: sorted(projects[value]) for value in sorted(projects) if len(projects[value]) > 1}
