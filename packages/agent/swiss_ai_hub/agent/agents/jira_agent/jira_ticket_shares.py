from collections import Counter
from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_grouping import JiraGrouping
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText


class JiraTicketShares:
    """The share of one part in all tickets, and within each value of a field."""

    @classmethod
    def lines(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The whole, at least one ticket"],
        request: Annotated[JiraCountRequest, "The part, and the field to give its share within"],
        condition: Annotated[str, "The condition that selected the tickets"],
    ) -> list[str]:
        request.refuse_share_of_a_part(condition)
        field = request.share.field
        values = field.values_of(tickets)
        meant = cls.meant(request, values)
        has = [not meant.isdisjoint(found) for found in values]
        part = f"{field}={' or '.join(sorted(meant))}"
        within = cls.within(tickets, field, condition)
        groupings = [JiraGrouping.of(group, tickets, request) for group in request.groups]
        left_out = [name for grouping in groupings for name in grouping.left_out]
        lines = [
            *(request.about_left_out(left_out, in_totals=True) if groupings else []),
            f"Share of {part} in the whole selection{within}: {JiraNumberText.share(sum(has), len(has))}"
            f"{'' if any(has) else '; no ticket here has it'}.",
        ]
        for group, grouping in zip(request.groups, groupings, strict=True):
            lines += cls._within_each(grouping, has, f"Share of {part} within each {group}{within}:")
        return lines

    @staticmethod
    def meant(
        request: Annotated[JiraCountRequest, "The part"],
        values: Annotated[list[list[str]], "Its field in every ticket"],
    ) -> set[str]:
        """The value as Jira writes it, or as asked for where no ticket has it."""
        there = {value for found in values for value in found}
        return request.share.field.spelled(request.share.value, sorted(there)) or {request.share.value}

    @staticmethod
    def within(
        tickets: Annotated[Sequence[JiraTicketOverview], "The whole"],
        field: Annotated[JiraFieldName | JiraExtraField, "The field of the part"],
        condition: Annotated[str, "The condition that selected the tickets"],
    ) -> str:
        """The share of one status among tickets selected by their category is no share of all tickets."""
        if field is not JiraFieldName.STATUS or not JiraFieldName.selects_by_status(condition):
            return ""
        if all(ticket.done is False for ticket in tickets):
            return ", within the open tickets only"
        return ", within the tickets this condition selects only"

    @classmethod
    def _within_each(cls, grouping: JiraGrouping, has: list[bool], title: str) -> list[str]:
        whole = grouping.counts
        part = Counter(value for found, hit in zip(grouping.values, has, strict=True) if hit for value in found)
        without = [hit for found, hit in zip(grouping.values, has, strict=True) if not found]
        lines = [f"{grouping.without_words}: {JiraNumberText.share(sum(without), len(without))}."] if without else []
        if not whole:
            return lines
        rates = {value: part[value] / number for value, number in whole.items()}
        ranked = sorted(rates, key=lambda value: (-rates[value], value))
        lines += cls._extremes(rates, ranked, grouping.field)
        lines += grouping.remarks()
        lines += [
            title,
            *(
                f"- {value}: {JiraNumberText.share(part[value], whole[value])}"
                for value in ranked[: grouping.MOST_ROWS]
            ),
        ]
        if len(ranked) > grouping.MOST_ROWS:
            lines.append(f"{len(ranked) - grouping.MOST_ROWS} more values are not shown.")
        return lines

    @staticmethod
    def _extremes(rates: dict[str, float], ranked: list[str], field: JiraFieldName | JiraExtraField) -> list[str]:
        """Without a single ticket of the part nothing is the highest."""
        if not any(rates.values()):
            return [f"Every {field.words} has 0 %."]
        if len(set(rates.values())) == 1:
            return [f"Every {field.words} has {JiraNumberText.rate(rates[ranked[0]])}."] if len(ranked) > 1 else []
        lines = []
        for word, rate in (("Highest", max(rates.values())), ("Lowest", min(rates.values()))):
            values = ", ".join(value for value in ranked if rates[value] == rate)
            lines.append(f"{word} share: {values} ({JiraNumberText.rate(rate)}).")
        return lines
