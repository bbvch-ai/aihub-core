from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField


class JiraGrouping(BaseModel):
    """The values of one field in each ticket. Tickets without a value are counted apart from the values: shown among
    them, "(none)" was named as the release with the highest share."""

    MOST_ROWS: ClassVar[int] = 100
    MOST_MIXED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    field: Annotated[JiraFieldName | JiraSprintField | JiraExtraField, Field(description="The field.")]
    values: Annotated[list[list[str]], Field(description="The values of each ticket, in the order of the tickets.")]
    left_out: Annotated[
        list[str], Field(description="The parts of `leave_out` that meant a value, as the model wrote them.")
    ] = []
    projects_of_value: Annotated[
        dict[str, list[str]], Field(description="Values whose tickets are in several projects, told only for versions.")
    ] = {}
    order: Annotated[
        list[str], Field(description="Sprints in the order of time; empty for values ordered by their numbers.")
    ] = []
    also_elsewhere: Annotated[
        str | None, Field(description="How many tickets were in sprints that are not listed.")
    ] = None

    @classmethod
    def of(
        cls,
        field: Annotated[JiraFieldName | JiraExtraField, "The field to group by"],
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, with the field loaded"],
        request: Annotated[JiraCountRequest, "Which values to leave out"],
    ) -> Self:
        everything = field.values_of(tickets)
        left_out = request.left_out(field, {value for found in everything for value in found})
        gone = {value for values in left_out.values() for value in values}
        values = [[value for value in found if value not in gone] for found in everything]
        return cls(
            field=field,
            values=values,
            left_out=list(left_out),
            projects_of_value=cls._shared(tickets, values) if cls._may_mix_versions(field, request) else {},
            order=field.order(tickets) if isinstance(field, JiraSprintField) else [],
            also_elsewhere=field.also_elsewhere(tickets) if isinstance(field, JiraSprintField) else None,
        )

    def remarks(
        self, summed: Annotated[bool, "Whether numbers are added up, beside which one of tickets confuses"] = False
    ) -> list[str]:
        """What to know about the numbers per value."""
        several = self._several_in_a_sum if summed else self._several_values
        found = (several, self.also_elsewhere, self._mixed_versions, self._not_with_the_epic)
        return [line for line in found if line]

    def sorted(self, numbers: Annotated[Mapping[str, int | Decimal], "By value"]) -> dict[str, int | Decimal]:
        """The highest number first, sprints by time."""
        if self.order:
            return {value: numbers[value] for value in self.order if value in numbers}
        return dict(sorted(numbers.items(), key=lambda item: (-item[1], item[0])))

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
        return f"Without {self.field.missing}{' other than those left out' if self.left_out else ''}"

    @property
    def missing_column(self) -> str:
        """`no fix version`, for the last row or column of a table."""
        return f"no {self._singular}"

    @property
    def _several_values(self) -> str | None:
        """How the numbers per value add up, for a field or a change of which a ticket can have several. Whether a field
        of the administrator can have several shows only in the tickets."""
        if self.field.plural and (self._several or isinstance(self.field, JiraFieldName)):
            other = " other than those left out" if self.left_out else ""
            one = sum(len(found) == 1 for found in self.values)
            return (
                f"With exactly one {self._singular}{other}: {JiraNumberText.tickets(one)}. With several, counted under "
                f"each: {self._several}."
            )
        if self.field is JiraFieldName.CHANGED_BY and self._several:
            return "A ticket changed by several people counts under each."
        return None

    @property
    def _several(self) -> int:
        return sum(len(found) > 1 for found in self.values)

    @property
    def _several_in_a_sum(self) -> str | None:
        return "A ticket with several of the values counts under each." if self._several else None

    @property
    def _singular(self) -> str:
        return self.field.missing.split(" ", 1)[1]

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
