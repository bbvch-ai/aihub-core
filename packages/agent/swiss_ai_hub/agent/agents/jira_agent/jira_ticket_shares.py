from collections import Counter
from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_grouping import JiraGrouping
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter

_ALWAYS_THERE = (JiraFieldName.TYPE, JiraFieldName.FIX_VERSION, JiraFieldName.OPEN_OR_DONE)
_MOST_VALUES = 40


class JiraTicketShares:
    """The share of one part in all tickets, and within each value of a field."""

    @classmethod
    def lines(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The whole, at least one ticket"],
        request: Annotated[JiraCountRequest, "The part, and the field to give its share within"],
        condition: Annotated[str, "The condition that selected the tickets"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> list[str]:
        request.refuse_share_of_a_part(condition, profile)
        field = request.share.field
        values = field.values_of(tickets)
        meant = cls.meant(request, values, known)
        if reason := cls.says_nothing(request, values, profile):
            return [reason]
        has = [not meant.isdisjoint(found) for found in values]
        part = f"{field}={' or '.join(sorted(meant))}"
        within = cls.within(tickets, field, condition, profile)
        groupings = [JiraGrouping.of(group, tickets, request) for group in request.groups]
        left_out = [name for grouping in groupings for name in grouping.left_out]
        lines = [
            *(request.about_left_out(left_out, in_totals=True) if groupings else []),
            f"Share of {part} in the whole selection{within}: {JiraNumberText.share(sum(has), len(has))}.",
        ]
        for group, grouping in zip(request.groups, groupings, strict=True):
            lines += cls._within_each(grouping, has, f"Share of {part} within each {group}{within}:")
        return lines

    @staticmethod
    def meant(
        request: Annotated[JiraCountRequest, "The part"],
        values: Annotated[list[list[str]], "Its field in every ticket"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> set[str]:
        """0 % is an answer only for a value that exists. "Open" may be no status here, and "0 of 228" would then say
        that nothing is open."""
        field = request.share.field
        there = sorted({value for found in values for value in found})
        listed = known.names(field) if field in _ALWAYS_THERE else []
        if meant := field.spelled(request.share.value, [*there, *listed]):
            return meant
        advice = (
            " For all open or all done tickets use share_of open_or_done=open or open_or_done=done."
            if field is JiraFieldName.STATUS
            else ""
        )
        more = f" and {len(there) - _MOST_VALUES} more" if len(there) > _MOST_VALUES else ""
        raise JiraCallRefusedError(
            f"No share is given: no ticket here has {field} {request.share.value}. Values of {field} in this "
            f"selection: {', '.join(there[:_MOST_VALUES]) or '(none)'}{more}.{advice}",
            RefusalReason.UNKNOWN_VALUE,
        )

    @classmethod
    def says_nothing(
        cls,
        request: Annotated[JiraCountRequest, "The part"],
        values: Annotated[list[list[str]], "Its field in every ticket"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> str | None:
        """Why there is no share by resolution."""
        if request.share.field is not JiraFieldName.RESOLUTION:
            return None
        reason = cls.one_resolution(values, profile) if any(values) else None
        return f"No share is given: {reason}. Tell the user so." if reason else None

    @staticmethod
    def one_resolution(
        values: Annotated[list[list[str]], "The resolution of every ticket, at least one"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> str | None:
        """Where only finished tickets are visible, "100 % fixed" is mostly the filter's doing, and so is "0 % resolved"
        among open ones. With several resolutions a share is a finding."""
        if profile.side is None or len({tuple(found) for found in values}) > 1:
            return None
        found = f"all found have the resolution {values[0][0]}" if values[0] else "none found has a resolution"
        return f"this profile sees only {profile.side} tickets, and {found}, so a percentage would mislead"

    @staticmethod
    def within(
        tickets: Annotated[Sequence[JiraTicketOverview], "The whole"],
        field: Annotated[JiraFieldName | JiraExtraField, "The field of the part"],
        condition: Annotated[str, "The condition that selected the tickets"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> str:
        """The share of one status among tickets selected by their category is no share of all tickets, nor is the
        share of bugs where the profile leaves the epics out."""
        by_status = field is JiraFieldName.STATUS
        by_condition = by_status and JiraFieldName.selects_by_status(condition)
        by_profile = (
            field.is_named_in(profile.text)
            if isinstance(field, JiraExtraField)
            else field in JiraFieldName.selected_by(profile.text)
        ) or (by_status and JiraFieldName.selects_by_status(profile.text))
        if not (by_condition or by_profile):
            return ""
        if by_status and all(ticket.done is False for ticket in tickets):
            return ", within the open tickets only"
        return f", within the tickets this {'condition' if by_condition else 'profile'} selects only"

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
