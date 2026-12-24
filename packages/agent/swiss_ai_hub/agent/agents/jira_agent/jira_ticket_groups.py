from collections import Counter
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extremes import JiraExtremes
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_grouping import JiraGrouping
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText

_STATUS_FIELDS = {JiraFieldName.STATUS, JiraFieldName.OPEN_OR_DONE}


class JiraTicketGroups(BaseModel):
    """The tickets counted per value of one field, or in a table of two. What an answer needs most comes first, as
    the end of a long result can be cut off."""

    MOST_COLUMNS: ClassVar[int] = 40
    MOST_COMPARED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    total: Annotated[int, Field(description="All tickets.")]
    groupings: Annotated[list[JiraGrouping], Field(description="The rows, and the columns of a table.")]
    counts: Annotated[
        list[dict[str, int]], Field(description="By grouping, the tickets per value, highest first, zeros included.")
    ]
    selected_by: Annotated[set[JiraFieldName], Field(description="The fields the tickets were already selected by.")]
    left_out: Annotated[list[str], Field(description="The values left out as asked.")] = []

    @classmethod
    def of(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, at least one"],
        request: Annotated[JiraCountRequest, "One or two fields"],
        condition: Annotated[str, "The condition that selected the tickets"],
        profile_filter: Annotated[str, "The profile's fixed filter, which the user did not write"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> Self:
        groupings = [JiraGrouping.of(field, tickets, request) for field in request.groups]
        by_status = any(JiraFieldName.selects_by_status(text) for text in (condition, profile_filter))
        counts = []
        for grouping in groupings:
            zeros = cls._always_listed(grouping.field, tickets, known)
            numbers = {value: 0 for value in zeros if not request.leaves_out(value)} | dict(grouping.counts)
            counts.append(dict(sorted(numbers.items(), key=lambda item: (-item[1], item[0]))))
        return cls(
            total=len(tickets),
            groupings=groupings,
            counts=counts,
            selected_by=JiraFieldName.selected_by(condition) | (_STATUS_FIELDS if by_status else set()),
            left_out=request.leave_out,
        )

    @property
    def lines(self) -> list[str]:
        more = len(self.counts[0]) - JiraGrouping.MOST_ROWS
        return [
            *([f"Left out of the values: {', '.join(self.left_out)}."] if self.left_out else []),
            *(self._without(grouping) for grouping in self.groupings if grouping.without),
            *JiraExtremes.lines(self._with_tickets),
            *(remark for grouping in self.groupings for remark in grouping.remarks),
            *(self._table if len(self.groupings) > 1 else self._list),
            *([f"{more} more values are not shown."] if more > 0 else []),
        ]

    @property
    def _with_tickets(self) -> dict[str, int]:
        """The lowest is the lowest that has tickets."""
        return {value: number for value, number in self.counts[0].items() if number}

    def _without(self, grouping: JiraGrouping) -> str:
        every = " (all)" if grouping.without == self.total else ""
        return f"{grouping.without_words}: {JiraNumberText.tickets(grouping.without)}{every}."

    @staticmethod
    def _always_listed(
        field: JiraFieldName, tickets: Sequence[JiraTicketOverview], known: JiraKnownValues
    ) -> list[str]:
        """Values that are named with 0: a release without bugs shall say "Bug: 0"."""
        if field is JiraFieldName.OPEN_OR_DONE:
            return ["open", "done", "unknown"]
        if field is JiraFieldName.TYPE:
            projects = sorted({ticket.project for ticket in tickets})
            return [name for project in projects for name in known.issue_types.get(project, [])]
        return []

    @property
    def _comparable(self) -> bool:
        return len(self._with_tickets) > 1 and len(self.counts[0]) <= self.MOST_COMPARED

    @property
    def _list(self) -> list[str]:
        if not self.counts[0]:
            return []
        rows = list(self.counts[0].items())[: JiraGrouping.MOST_ROWS]
        return [
            f"Tickets per {self.groupings[0].field} (for shares call again with share_of):",
            *(f"- {value}: {number}{self._beside(number)}" for value, number in rows),
        ]

    def _beside(self, number: int) -> str:
        highest = max(self.counts[0].values())
        if self._comparable and number < highest:
            return f" ({highest - number} fewer than the highest)"
        if number == self.total and self.groupings[0].field not in self.selected_by:
            return " (all, 100 %)"
        return ""

    @property
    def _table(self) -> list[str]:
        """Tickets without a value are the last row and the last column."""
        rows, columns = self.groupings
        names = list(self.counts[1])[: self.MOST_COLUMNS]
        cells = self._cells
        title = [rows.field, *names, *([columns.missing_column] if columns.without else []), "all"]
        shown = [(value, value, number) for value, number in self.counts[0].items()][: JiraGrouping.MOST_ROWS]
        if rows.without:
            shown.append((rows.missing_column, None, rows.without))
        ends = [str(columns.without)] if columns.without else []
        hidden = len(self.counts[1]) - self.MOST_COLUMNS
        return [
            *self._row_differences,
            f"Tickets per {rows.field} (rows) and {columns.field} (columns):",
            " | ".join(title),
            *(
                " | ".join(
                    [
                        label,
                        *(str(cells[value, name]) for name in names),
                        *([str(cells[value, None])] if columns.without else []),
                        str(number),
                    ]
                )
                for label, value, number in shown
            ),
            " | ".join(["all", *(str(self.counts[1][name]) for name in names), *ends, str(self.total)]),
            *([f"{hidden} more columns are not shown."] if hidden > 0 else []),
        ]

    @property
    def _cells(self) -> Counter[tuple[str | None, str | None]]:
        """The tickets by row and column; None stands for no value."""
        rows, columns = self.groupings
        return Counter(
            (row, column)
            for row_values, column_values in zip(rows.values, columns.values, strict=True)
            for row in row_values or [None]
            for column in column_values or [None]
        )

    @property
    def _row_differences(self) -> list[str]:
        if not self._comparable:
            return []
        highest = max(self.counts[0].values())
        fewer = [
            f"{value} {highest - number} fewer" for value, number in self._with_tickets.items() if number < highest
        ]
        return [f"Row totals against the highest ({highest}): {', '.join(fewer)}."] if fewer else []
