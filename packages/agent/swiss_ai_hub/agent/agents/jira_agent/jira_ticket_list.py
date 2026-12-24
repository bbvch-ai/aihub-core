from collections.abc import Callable, Sequence
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_lines import JiraSprintLines
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_count import JiraTicketCount

_TIMES = (JiraFieldName.CREATED, JiraFieldName.UPDATED, JiraFieldName.RESOLVED)
_SORT_NAMES = {JiraFieldName.CREATED, JiraFieldName.UPDATED, JiraFieldName.RESOLVED, JiraFieldName.DUE}


class JiraTicketList(BaseModel):
    """One page of tickets, a row each, with the totals above. Words looked for split it in two: the tickets that have
    one of them and those that have none."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    selected: Annotated[
        list[JiraTicketOverview] | JiraChangedTickets,
        Field(description="The tickets by project and number, or in backlog order; or those with a past change."),
    ]
    condition: Annotated[str, Field(description="The whole condition beside the arguments, typed JQL included.")]
    profile: Annotated[JiraProfileFilter, Field(description="The profile's fixed filter, no part of the condition.")]
    columns: Annotated[
        list[JiraFieldName | JiraSprintField | JiraExtraField],
        Field(description="Besides key, title, type and status."),
    ]
    sort: Annotated[JiraFieldName | None, Field(description="A date, or the backlog order the tickets are in.")]
    oldest_first: Annotated[bool, Field(description="The earliest date first.")]
    page: Annotated[int, Field(description="From 1.")]
    terms: Annotated[list[str], Field(description="The words looked for, empty without any.")]
    place: Annotated[JiraTermPlace, Field(description="Where the words were looked for.")]
    time_zone: Annotated[str, Field(description="The zone every time is in.")]
    room: Annotated[int, Field(description="How many tokens the rows may take.")]
    counter: Annotated[Callable[[str], list[int]], Field(description="The model's tokenizer.")]
    sprints: Annotated[
        JiraSprintField | None, Field(description="The sprints the condition asks for; None if it asks for none.")
    ] = None

    @property
    def lines(self) -> list[str]:
        if self._changed is None and not self._tickets:
            return [JiraTicketCount.nothing(self._in_comments, self.profile)]
        total = (
            self._changed.summary(self.condition, self.profile)
            if self._changed is not None
            else f"Total: {self._matching}."
        )
        if not self._tickets:
            return [total]
        words, parts = self._parts
        return [
            total,
            *JiraSprintLines.of_each(self.sprints, self._tickets, self.condition, self.profile),
            *words,
            *self._order,
            f"Link of a ticket: {self._tickets[0].url.removesuffix(self._tickets[0].key)}<key>",
            self._titles,
            *(line for title, tickets in parts for line in [*title, *self._rows(tickets, self.room // len(parts))]),
        ]

    @property
    def _changed(self) -> JiraChangedTickets | None:
        """Nothing selected at all is said as without a change."""
        changed = isinstance(self.selected, JiraChangedTickets) and self.selected.looked_at != 0
        return self.selected if changed else None

    @property
    def _tickets(self) -> list[JiraTicketOverview]:
        return self.selected.tickets if isinstance(self.selected, JiraChangedTickets) else self.selected

    @property
    def _in_comments(self) -> bool:
        return bool(self.terms) and self.place is JiraTermPlace.COMMENTS

    @property
    def _matching(self) -> str:
        number = len(self._tickets)
        return "1 ticket matches" if number == 1 else f"{number} tickets match"

    @property
    def _parts(self) -> tuple[list[str], list[tuple[list[str], list[JiraTicketOverview]]]]:
        if not self.terms or self._in_comments:
            return [], [([], self._sorted(self._tickets))]
        words = JiraTermMatch.of(self._tickets, self.terms, self.place)
        return words.lines, [
            ([f"With at least one of the words ({len(words.with_words)}):"], self._sorted(words.with_words)),
            ([f"With none of the words ({len(words.without_words)}):"], self._sorted(words.without_words)),
        ]

    def _sorted(self, tickets: Sequence[JiraTicketOverview]) -> list[JiraTicketOverview]:
        """Tickets without the date come last whatever the direction."""
        if self.sort in _SORT_NAMES:
            dated = [ticket for ticket in tickets if self.sort.date_of(ticket)]
            undated = [ticket for ticket in tickets if not self.sort.date_of(ticket)]
            return [*sorted(dated, key=self.sort.date_of, reverse=not self.oldest_first), *undated]
        if self._changed is not None and self.sort is None:
            return sorted(tickets, key=lambda ticket: ticket.history[0].created, reverse=not self.oldest_first)
        return list(tickets)

    @property
    def _order(self) -> list[str]:
        direction = "earliest" if self.oldest_first else "latest"
        zone = f"in the time zone {self.time_zone}."
        lines = []
        if self.sort is JiraFieldName.RANK:
            lines.append("In backlog order, highest first.")
        elif self.sort is not None:
            lines.append(f"Sorted by {self.sort.words}, {direction} first; tickets without this date come last.")
        if self._changed is not None:
            by_change = "" if self.sort else f"Sorted by the change, {direction} first. "
            lines.append(f"{by_change}Times of the changes are {zone}")
        if any(
            column.shows_times if isinstance(column, JiraExtraField) else column in _TIMES for column in self.columns
        ):
            lines.append(f"Times are {zone}")
        return lines

    @property
    def _titles(self) -> str:
        change = ["latest such change"] if self._changed is not None else []
        names = [column.column for column in self.columns]
        return " | ".join(["key", "title", "type", "status (open or done)", *change, *names])

    def _row(self, ticket: JiraTicketOverview) -> str:
        cells = [
            ticket.key,
            " ".join(ticket.summary.split()),
            JiraFieldName.TYPE.cell(ticket),
            f"{JiraFieldName.STATUS.cell(ticket)} ({JiraFieldName.OPEN_OR_DONE.cell(ticket)})",
            *([JiraChangedTickets.latest(ticket)] if self._changed is not None else []),
            *(column.cell(ticket) for column in self.columns),
        ]
        return " | ".join(cells)

    def _rows(self, tickets: Sequence[JiraTicketOverview], room: int) -> list[str]:
        pages: list[list[str]] = [[]]
        left = room
        for ticket in tickets:
            row = self._row(ticket)
            size = len(self.counter(row)) + 1
            if size > left and pages[-1]:
                pages.append([])
                left = room
            pages[-1].append(row)
            left -= size
        number = max(1, self.page)
        if number > len(pages):
            return [f"There is no page {number}; the last one is {len(pages)}."]
        if len(pages) == 1:
            return pages[0]
        first = sum(map(len, pages[: number - 1])) + 1
        rows = pages[number - 1]
        more = f" Page {number + 1} shows the next ones." if number < len(pages) else ""
        return [f"Rows {first} to {first + len(rows) - 1} of {len(tickets)}.{more}", *rows]
