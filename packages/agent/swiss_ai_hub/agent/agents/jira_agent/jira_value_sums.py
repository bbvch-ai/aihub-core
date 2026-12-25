from decimal import Decimal
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraCustomField, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extremes import JiraExtremes
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_grouping import JiraGrouping
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_shares import JiraTicketShares

_UNKNOWN = "with an unknown status"


class JiraValueSums(BaseModel):
    """Story points, or another number field, added up: one sum for each project and field, since teams estimate in
    their own way and Jira has two fields for story points. They are never added together."""

    MOST_COMPARED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    tickets: Annotated[list[JiraTicketOverview], Field(description="At least one, with the field and status loaded.")]
    request: Annotated[JiraCountRequest, Field(description="What to add up, and per what.")]
    condition: Annotated[str, Field(description="The condition that selected the tickets.")]
    profile: Annotated[JiraProfileFilter, Field(description="The profile's fixed filter, no part of the condition.")]
    known: Annotated[JiraKnownValues, Field(description="The values Jira has.")]

    @property
    def lines(self) -> list[str]:
        """Tickets of the part, if a share is asked for, are told once for all sums."""
        if self.request.share and (reason := self._share_says_nothing):
            return [reason]
        part = self._part
        lines, several = [], 0
        for project in self._projects:
            own = self._of([ticket for ticket in self.tickets if ticket.project == project])
            fields = [field for field in self.request.summed.fields if own._numbers(field)]
            several += len(fields)
            if not fields:
                lines.append(f"{project}: no {self._words} found; {JiraNumberText.tickets(len(own.tickets))}.")
            elif part is not None:
                lines += own._not_estimated(part)
            for field in fields:
                lines += own._sums(field) if part is None else own._shares(field, part)
        return [*self._remarks, *(["Each sum stands for itself; never add them up."] if several > 1 else []), *lines]

    @property
    def _projects(self) -> list[str]:
        """Grouped by project, these are the values, so one to leave out has no sum either."""
        found = sorted({ticket.project for ticket in self.tickets})
        if JiraFieldName.PROJECT not in self.request.groups:
            return found
        left_out = self.request.left_out(JiraFieldName.PROJECT, found).values()
        return [project for project in found if not any(project in names for names in left_out)]

    def _of(self, tickets: list[JiraTicketOverview]) -> Self:
        return self.model_copy(update={"tickets": tickets})

    @property
    def _words(self) -> str:
        return self.request.summed.words

    def _with_unit(self, number: Decimal) -> str:
        """An additional field has only its name, which stands before the number anyway."""
        plain = JiraNumberText.plain(number)
        if self.request.summed.name != "story_points":
            return plain
        return f"{plain} story point{'' if number == 1 else 's'}"

    @property
    def _by_status(self) -> bool:
        """Done and not done would then only repeat the condition, or be a part nobody asked for."""
        return self.profile.done_is_settled_by(self.condition) is not None

    @property
    def _share_says_nothing(self) -> str | None:
        return JiraTicketShares.says_nothing(
            self.request, self.request.share.field.values_of(self.tickets), self.profile
        )

    @property
    def _part(self) -> set[str] | None:
        """The keys of the tickets that are the part of a share."""
        if self.request.share is None:
            return None
        self.request.refuse_share_of_a_part(self.condition, self.profile)
        values = self.request.share.field.values_of(self.tickets)
        meant = JiraTicketShares.meant(self.request, values, self.known)
        return {ticket.key for ticket, found in zip(self.tickets, values, strict=True) if not meant.isdisjoint(found)}

    @property
    def _remarks(self) -> list[str]:
        """On the groups of all tickets, whatever the project."""
        lines = []
        for group in self.request.groups:
            grouping = JiraGrouping.of(group, self.tickets, self.request)
            in_totals = group is not JiraFieldName.PROJECT
            lines += [*self.request.about_left_out(grouping.left_out, in_totals), *grouping.remarks(summed=True)]
        if reason := self._not_split:
            lines.append(reason)
        if self.request.share:
            lines.append(f"These are shares of the {self._words}, not of the tickets.")
        return lines

    @property
    def _not_split(self) -> str | None:
        """Why there is no done and not done, which a user asks for next. A share has no such numbers anyway."""
        reason = self.profile.done_is_settled_by(self.condition)
        consequences = [
            *(["the points are not split into done and not done"] if self.request.share is None else []),
            *([f"this is not all of each {self.request.groups[0].words}"] if self.request.groups else []),
        ]
        return f"{reason}, so {' and '.join(consequences)}." if reason and consequences else None

    def _value(self, ticket: JiraTicketOverview, field: JiraCustomField) -> Decimal | None:
        return self.request.summed.value_in(ticket, field)

    def _numbers(self, field: JiraCustomField) -> list[Decimal]:
        return [number for ticket in self.tickets if (number := self._value(ticket, field)) is not None]

    def _total(self, field: JiraCustomField) -> Decimal:
        return sum(self._numbers(field), Decimal(0))

    def _label(self, field: JiraCustomField) -> str:
        return f"{self.tickets[0].project}, {field.name}"

    def _sums(self, field: JiraCustomField) -> list[str]:
        numbers = self._numbers(field)
        average = JiraNumberText.plain((sum(numbers) / len(numbers)).quantize(Decimal("0.01")))
        over = "the 1 ticket" if len(numbers) == 1 else f"the {len(numbers)} tickets"
        lines = [f"{self._label(field)}: {self._amount(field)}. Average over {over} with a value: {average}."]
        for group in self.request.groups:
            lines += self._per_value(field, group) if group is not JiraFieldName.PROJECT else []
        return lines

    def _amount(self, field: JiraCustomField) -> str:
        """`11 story points (2 done, 18.2 %; 9 not done, 81.8 %) on 3 tickets; 1 ticket has none`. None means in no
        field, as the points may stand in the other one."""
        total, without = self._total(field), self._without_any
        none = f"; {JiraNumberText.tickets(without)} {'has' if without == 1 else 'have'} none" if without else ""
        sides = "; ".join(
            f"{JiraNumberText.plain(number)} {words}{f', {JiraNumberText.percent(number, total)}' if total > 0 else ''}"
            for words, number in self._sides(field).items()
        )
        return (
            f"{self._with_unit(total)}{f' ({sides})' if sides else ''} on "
            f"{JiraNumberText.tickets(len(self._numbers(field)))}{none}"
        )

    @property
    def _without_any(self) -> int:
        """Tickets without a value in any of the fields."""
        return sum(
            all(self._value(ticket, own) is None for own in self.request.summed.fields) for ticket in self.tickets
        )

    def _none_there(self, name: str) -> str | None:
        """None when the values stand in the other field of the same tickets: that is no ticket without points."""
        without = self._without_any
        return f"{name}: none on {JiraNumberText.tickets(without)}" if without else None

    def _sides(self, field: JiraCustomField) -> dict[str, Decimal]:
        """Tickets whose status has no category only where there are some."""
        if self._by_status:
            return {}
        sides = {
            words: self._of([ticket for ticket in self.tickets if ticket.done is side])._total(field)
            for side, words in ((True, "done"), (False, "not done"), (None, _UNKNOWN))
        }
        return {words: number for words, number in sides.items() if number or words != _UNKNOWN}

    def _members(self, grouping: JiraGrouping) -> dict[str, Self]:
        members: dict[str, list[JiraTicketOverview]] = {}
        for ticket, found in zip(self.tickets, grouping.values, strict=True):
            for value in found:
                members.setdefault(value, []).append(ticket)
        return {value: self._of(own) for value, own in members.items()}

    def _per_value(self, field: JiraCustomField, group: JiraFieldName) -> list[str]:
        """The highest and the lowest are among the values that have a number at all."""
        grouping = JiraGrouping.of(group, self.tickets, self.request)
        members = self._members(grouping)
        numbers = grouping.sorted({value: own._total(field) for value, own in members.items() if own._numbers(field)})
        empty = [value for value, own in members.items() if value not in numbers and own._without_any]
        rows = {value: members[value] for value in [*numbers, *empty][: JiraGrouping.MOST_ROWS]}
        without = self._of([ticket for ticket, found in zip(self.tickets, grouping.values, strict=True) if not found])
        if without._numbers(field) or without._without_any:
            rows[grouping.missing_column] = without
        compared = 1 < len(numbers) <= self.MOST_COMPARED and not grouping.order
        hidden = len(numbers) + len(empty) - JiraGrouping.MOST_ROWS
        label = self._label(field)
        return [
            *JiraExtremes.lines(numbers, f"{label}, highest", "Lowest"),
            *([f"{label} per {group}:"] if rows else []),
            *self._table(field, str(group), rows, max(numbers.values()) if compared else None),
            *([f"{hidden} more values are not shown."] if hidden > 0 else []),
        ]

    def _table(self, field: JiraCustomField, group: str, rows: dict[str, Self], highest: Decimal | None) -> list[str]:
        """Every column says what it adds up: from "2 done" in a row of text the tickets done were given as the points.
        A dash where nothing was estimated, as 0 would be read as an estimate."""
        sides = list(self._sides(field))
        titles = [group, self._words, *(f"{self._words} {side}" for side in sides)]
        some_without = any(own._without_any for own in rows.values())
        table = []
        for name, own in rows.items():
            split = own._sides(field)
            numbers = [own._total(field), *(split.get(side, Decimal(0)) for side in sides)]
            numbers += [highest - numbers[0]] if highest is not None else []
            cells = [JiraNumberText.plain(number) if own._numbers(field) else "-" for number in numbers]
            table.append(" | ".join([name, *cells, *([str(own._without_any)] if some_without else [])]))
        titles += ["less than the highest"] if highest is not None else []
        titles += [f"tickets without {self._words}"] if some_without else []
        return [" | ".join(titles), *table] if table else []

    def _shares(self, field: JiraCustomField, part: set[str]) -> list[str]:
        """Of each value too, with a group."""
        share = self.request.share
        within = JiraTicketShares.within(self.tickets, share.field, self.condition, self.profile)
        title = f"{self._label(field)}, share of {share.field}={share.value}"
        lines = [f"{title}{within}: {self._share(field, part)}."]
        for group in self.request.groups:
            grouping = JiraGrouping.of(group, self.tickets, self.request)
            everyone = self._members(grouping)
            members = {value: own for value, own in everyone.items() if own._numbers(field)}
            empty = [own._none_there(f"- {value}") for value, own in everyone.items() if value not in members]
            ordered = grouping.sorted({value: own._total(field) for value, own in members.items()})
            without = self._of([t for t, found in zip(self.tickets, grouping.values, strict=True) if not found])
            hidden = len(ordered) - JiraGrouping.MOST_ROWS
            if without._numbers(field):
                lines.append(f"{title}, {self._lower(grouping.without_words)}: {without._share(field, part)}.")
            lines += [
                f"{title} within each {group}{within}:",
                *(
                    f"- {value}: {members[value]._share(field, part)}"
                    for value in list(ordered)[: JiraGrouping.MOST_ROWS]
                ),
                *([f"{hidden} more values are not shown."] if hidden > 0 else []),
                *(row for row in empty if row),
            ]
        return lines

    def _not_estimated(self, part: set[str]) -> list[str]:
        """`0 of 8` for bugs nobody estimated would be read as bugs that take no effort."""
        if not self._without_any:
            return []
        share = self.request.share
        own = self._of([ticket for ticket in self.tickets if ticket.key in part])
        of_part = f"; {own._without_any} of {len(own.tickets)} with {share.field}={share.value}" if own.tickets else ""
        return [
            f"{self.tickets[0].project}, without {self._words}: {self._without_any} of "
            f"{JiraNumberText.tickets(len(self.tickets))}{of_part}."
        ]

    @staticmethod
    def _lower(name: str) -> str:
        return f"{name[0].lower()}{name[1:]}"

    def _share(self, field: JiraCustomField, part: set[str]) -> str:
        whole = self._total(field)
        if whole <= 0:
            return f"no share, as the sum is {JiraNumberText.plain(whole)}"
        return JiraNumberText.share(self._of([t for t in self.tickets if t.key in part])._total(field), whole)
