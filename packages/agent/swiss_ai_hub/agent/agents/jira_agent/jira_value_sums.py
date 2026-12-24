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
        part = self._part
        lines, several = [], 0
        for project in sorted({ticket.project for ticket in self.tickets}):
            own = self._of([ticket for ticket in self.tickets if ticket.project == project])
            fields = [field for field in self.request.summed.fields if own._numbers(field)]
            several += len(fields)
            if not fields:
                lines.append(f"{project}: no {self._words} found; {JiraNumberText.tickets(len(own.tickets))}.")
            for field in fields:
                lines += own._sums(field) if part is None else own._shares(field, part)
        return [*self._remarks, *(["Each sum stands for itself; never add them up."] if several > 1 else []), *lines]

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
        return JiraFieldName.selects_by_status(self.condition) or self.profile.settles_done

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
        lines = [
            remark
            for group in self.request.groups
            for remark in JiraGrouping.of(group, self.tickets, self.request).remarks
        ]
        if self.request.groups and self._by_status:
            group = self.request.groups[0].words
            lines.append(f"The condition or the profile selects by status, so this is not all of each {group}.")
        if self.request.share:
            lines.append(f"These are shares of the {self._words}, not of the tickets.")
        return lines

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
        lines = [
            f"{self._label(field)}: {self._amount(field, percent=True)}. Average over {over} with a value: {average}."
        ]
        for group in self.request.groups:
            lines += self._per_value(field, group) if group is not JiraFieldName.PROJECT else []
        return lines

    def _amount(self, field: JiraCustomField, percent: bool = False) -> str:
        """`11 story points (2 done, 9 not done) on 3 tickets; 1 ticket has none`. None means in no field, as the points
        may stand in the other one."""
        total = self._total(field)
        without = sum(
            all(self._value(ticket, own) is None for own in self.request.summed.fields) for ticket in self.tickets
        )
        none = f"; {JiraNumberText.tickets(without)} {'has' if without == 1 else 'have'} none" if without else ""
        return (
            f"{self._with_unit(total)}{self._sides(field, total, percent)} on "
            f"{JiraNumberText.tickets(len(self._numbers(field)))}{none}"
        )

    def _sides(self, field: JiraCustomField, total: Decimal, percent: bool) -> str:
        if self._by_status:
            return ""
        listed = []
        for side, words in ((True, "done"), (False, "not done"), (None, "with an unknown status")):
            number = self._of([ticket for ticket in self.tickets if ticket.done is side])._total(field)
            share = f", {JiraNumberText.percent(number, total)}" if percent and total > 0 else ""
            listed += [f"{JiraNumberText.plain(number)} {words}{share}"] if number or side is not None else []
        return f" ({'; '.join(listed) if percent else ', '.join(listed)})"

    def _members(self, grouping: JiraGrouping) -> dict[str, Self]:
        members: dict[str, list[JiraTicketOverview]] = {}
        for ticket, found in zip(self.tickets, grouping.values, strict=True):
            for value in found:
                members.setdefault(value, []).append(ticket)
        return {value: self._of(own) for value, own in members.items()}

    def _per_value(self, field: JiraCustomField, group: JiraFieldName) -> list[str]:
        """The highest and the lowest among the values that have a number at all."""
        grouping = JiraGrouping.of(group, self.tickets, self.request)
        members = self._members(grouping)
        numbers = grouping.sorted({value: own._total(field) for value, own in members.items() if own._numbers(field)})
        empty = {value: own for value, own in members.items() if value not in numbers}
        highest = max(numbers.values(), default=Decimal(0))
        compared = 1 < len(numbers) <= self.MOST_COMPARED
        rows = [
            f"- {value}: {members[value]._amount(field)}"
            + (
                f"; {JiraNumberText.plain(highest - number)} less than the highest"
                if compared and number < highest
                else ""
            )
            for value, number in numbers.items()
        ]
        rows += [f"- {value}: none on {JiraNumberText.tickets(len(own.tickets))}" for value, own in empty.items()]
        without = self._of([ticket for ticket, found in zip(self.tickets, grouping.values, strict=True) if not found])
        hidden = len(rows) - JiraGrouping.MOST_ROWS
        label = self._label(field)
        words = grouping.without_words
        return [
            *([f"{label}, {words[0].lower()}{words[1:]}: {without._amount(field)}."] if without.tickets else []),
            *JiraExtremes.lines(numbers, f"{label}, highest", "Lowest"),
            *([f"{label} per {group}:"] if rows else []),
            *rows[: JiraGrouping.MOST_ROWS],
            *([f"{hidden} more values are not shown."] if hidden > 0 else []),
        ]

    def _shares(self, field: JiraCustomField, part: set[str]) -> list[str]:
        """Of each value too, with a group."""
        share = self.request.share
        within = JiraTicketShares.within(self.tickets, share.field, self.condition, self.profile)
        title = f"{self._label(field)}, share of {share.field}={share.value}"
        lines = [f"{title}{within}: {self._share(field, part)}."]
        for group in self.request.groups:
            grouping = JiraGrouping.of(group, self.tickets, self.request)
            members = {value: own for value, own in self._members(grouping).items() if own._numbers(field)}
            ordered = grouping.sorted({value: own._total(field) for value, own in members.items()})
            lines += [
                f"{title} within each {group}{within}:",
                *(
                    f"- {value}: {members[value]._share(field, part)}"
                    for value in list(ordered)[: JiraGrouping.MOST_ROWS]
                ),
            ]
        return lines

    def _share(self, field: JiraCustomField, part: set[str]) -> str:
        whole = self._total(field)
        if whole <= 0:
            return f"no share, as the sum is {JiraNumberText.plain(whole)}"
        return JiraNumberText.share(self._of([t for t in self.tickets if t.key in part])._total(field), whole)
