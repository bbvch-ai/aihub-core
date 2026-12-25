from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_done_count import JiraDoneCount
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extremes import JiraExtremes
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_grouping import JiraGrouping
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_shares import JiraTicketShares

_EPIC = JiraFieldName.EPIC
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
    one_side: Annotated[
        bool, Field(description="Whether the profile sees finished, open, resolved or unresolved tickets only.")
    ] = False
    selected_by: Annotated[set[str], Field(description="The fields the tickets were already selected by.")]
    about_left_out: Annotated[list[str], Field(description="Which values were left out as asked.")] = []
    no_percentage: Annotated[
        str | None, Field(description="Why a percentage of a resolution would mislead, when grouped by it.")
    ] = None
    progress: Annotated[
        dict[str, JiraDoneCount], Field(description="By epic or sprint, how many are done; only for those alone.")
    ] = {}
    no_progress: Annotated[
        str | None, Field(description="Why the epics or sprints have no numbers of done tickets.")
    ] = None
    types_without_epic: Annotated[dict[str, int], Field(description="The types of the tickets without an epic.")] = {}

    @classmethod
    def of(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, at least one"],
        request: Annotated[JiraCountRequest, "One or two fields"],
        condition: Annotated[str, "The condition that selected the tickets"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> Self:
        groupings = [JiraGrouping.of(field, tickets, request) for field in request.groups]
        counts, left_out = [], {name for grouping in groupings for name in grouping.left_out}
        for grouping in groupings:
            zeros = cls._always_listed(grouping.field, tickets, known)
            gone = request.left_out(grouping.field, zeros)
            left_out |= gone.keys()
            listed = [value for value in zeros if not any(value in values for values in gone.values())]
            counts.append(grouping.sorted(dict.fromkeys(listed, 0) | dict(grouping.counts)))
        alone = groupings[0] if len(groupings) == 1 else None
        by_epic = next((grouping for grouping in groupings if grouping.field is _EPIC), None)
        has_progress = alone is not None and (alone.field is _EPIC or isinstance(alone.field, JiraSprintField))
        return cls(
            total=len(tickets),
            groupings=groupings,
            counts=counts,
            one_side=profile.side is not None,
            selected_by=cls._settled(groupings, condition, profile),
            about_left_out=request.about_left_out(left_out, in_totals=False),
            no_percentage=cls._no_percentage(tickets, request, profile),
            types_without_epic=cls._types_without_epic(tickets, by_epic) if by_epic else {},
            **(cls._progress(tickets, alone, condition, profile) if has_progress else {}),
        )

    @staticmethod
    def _settled(groupings: Sequence[JiraGrouping], condition: str, profile: JiraProfileFilter) -> set[str]:
        """With one side visible, every ticket has the same side, and often one status and one resolution."""
        selections = (condition, profile.text)
        selected = {field for selection in selections for field in JiraFieldName.selected_by(selection)}
        by_status = profile.side is not None or bool(selected & _STATUS_FIELDS)
        extra = {
            grouping.field.name
            for grouping in groupings
            if isinstance(grouping.field, JiraExtraField) and any(map(grouping.field.is_named_in, selections))
        }
        return {
            *selected,
            *(_STATUS_FIELDS if by_status else ()),
            *({JiraFieldName.RESOLUTION} if profile.side else ()),
            *extra,
        }

    @staticmethod
    def _no_percentage(
        tickets: Sequence[JiraTicketOverview], request: JiraCountRequest, profile: JiraProfileFilter
    ) -> str | None:
        """A model works out "100 %" from the bare number itself. Judged by all tickets, those left out as well."""
        if JiraFieldName.RESOLUTION not in request.groups:
            return None
        reason = JiraTicketShares.one_resolution(JiraFieldName.RESOLUTION.values_of(tickets), profile)
        return f"Give no percentage: {reason}. If the user wants one, tell them so." if reason else None

    @classmethod
    def _progress(
        cls,
        tickets: Sequence[JiraTicketOverview],
        grouping: JiraGrouping,
        condition: str,
        profile: JiraProfileFilter,
    ) -> dict[str, Any]:
        """Of each epic or sprint. Among the open tickets alone every one has 0 done, which would be read as its
        progress."""
        if reason := profile.done_is_settled_by(condition):
            return {"no_progress": f"{reason}, so this is not the progress of the {grouping.field}."}
        members: dict[str, list[JiraTicketOverview]] = {}
        for ticket, found in zip(tickets, grouping.values, strict=True):
            for value in found:
                members.setdefault(value, []).append(ticket)
        return {"progress": {value: JiraDoneCount.of(own, condition, profile) for value, own in members.items()}}

    @staticmethod
    def _types_without_epic(tickets: Sequence[JiraTicketOverview], grouping: JiraGrouping) -> dict[str, int]:
        without = [ticket for ticket, found in zip(tickets, grouping.values, strict=True) if not found]
        types = Counter(name for found in JiraFieldName.TYPE.values_of(without) for name in found)
        return dict(sorted(types.items(), key=lambda item: (-item[1], item[0])))

    @property
    def lines(self) -> list[str]:
        more = len(self.counts[0]) - JiraGrouping.MOST_ROWS
        return [
            *self.about_left_out,
            *([self.no_percentage] if self.no_percentage else []),
            *(self._without(grouping) for grouping in self.groupings if grouping.without),
            *JiraExtremes.lines(self._with_tickets),
            *(remark for grouping in self.groupings for remark in grouping.remarks),
            *([self.no_progress] if self.no_progress else []),
            *(self._table if len(self.groupings) > 1 else self._list),
            *([f"{more} more values are not shown."] if more > 0 else []),
        ]

    @property
    def _with_tickets(self) -> dict[str, int]:
        """The lowest is the lowest that has tickets."""
        return {value: number for value, number in self.counts[0].items() if number}

    def _without(self, grouping: JiraGrouping) -> str:
        settled = self.one_side and grouping.field is JiraFieldName.RESOLUTION
        every = " (all)" if grouping.without == self.total and not settled else ""
        types = ", ".join(f"{number} {name}" for name, number in self.types_without_epic.items())
        listed = f" ({types})" if types and grouping.field is _EPIC else ""
        return f"{grouping.without_words}: {JiraNumberText.tickets(grouping.without)}{listed}{every}."

    @staticmethod
    def _always_listed(
        field: JiraFieldName | JiraExtraField, tickets: Sequence[JiraTicketOverview], known: JiraKnownValues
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
        advice = " (for shares call again with share_of)" if self._gives_shares else ""
        return [
            f"Tickets per {self.groupings[0].field}{advice}:",
            *(
                f"- {value}: {self.progress[value].of_row}"
                if value in self.progress
                else f"- {value}: {number}{self._beside(number)}"
                for value, number in rows
            ),
        ]

    @property
    def _gives_shares(self) -> bool:
        """Where one side is visible a share of a status is refused, and of a resolution if all have the same."""
        field = self.groupings[0].field
        refused = field is JiraFieldName.STATUS or (field is JiraFieldName.RESOLUTION and len(self._with_tickets) < 2)
        return not (self.one_side and refused)

    def _beside(self, number: int) -> str:
        highest = max(self.counts[0].values())
        if self._comparable and number < highest:
            return f" ({highest - number} fewer than the highest)"
        if number == self.total and str(self.groupings[0].field) not in self.selected_by:
            return " (all, 100 %)"
        return ""

    @property
    def _table(self) -> list[str]:
        """Tickets without a value are the last row and the last column."""
        rows, columns = self.groupings
        names = list(self.counts[1])[: self.MOST_COLUMNS]
        cells = self._cells
        title = [str(rows.field), *names, *([columns.missing_column] if columns.without else []), "all"]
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
