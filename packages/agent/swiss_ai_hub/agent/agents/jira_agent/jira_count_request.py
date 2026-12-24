from collections.abc import Collection, Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketField

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_share_of import JiraShareOf
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace


class JiraCountRequest(BaseModel):
    """What a call wants to know about the selected tickets: numbers per value, or the share of a part."""

    model_config = ConfigDict(frozen=True)

    groups: Annotated[
        list[JiraFieldName | JiraSprintField | JiraExtraField],
        Field(description="At most two fields, or one with a share."),
    ] = []
    share: Annotated[JiraShareOf | None, Field(description="The part whose share is wanted.")] = None
    summed: Annotated[
        JiraExtraField | None, Field(description="A number to add up instead of counting tickets, e.g. story points.")
    ] = None
    leave_out: Annotated[
        list[str], Field(description="Values of the groups to leave out; a trailing * matches every beginning.")
    ] = []

    @classmethod
    def from_arguments(
        cls,
        group_by: Annotated[Sequence[str] | str | None, "Up to two fields"] = None,
        share_of: Annotated[Sequence[str] | str | None, "`field=value`"] = None,
        leave_out: Annotated[Sequence[str] | str | None, "Values of the groups"] = None,
        words_in: Annotated[JiraTermPlace | None, "Where words are looked for, None without words"] = None,
        sum_of: Annotated[str | None, "A number field"] = None,
        extra: Annotated[JiraExtraFields | None, "The fields beside those every Jira has"] = None,
    ) -> Self:
        extra = extra or JiraExtraFields()
        groups, share = JiraFieldName.groups(group_by, extra), JiraShareOf.from_argument(share_of, extra)
        summed = extra.summed(sum_of)
        if summed and len(groups) > 1:
            raise JiraCallRefusedError("sum_of takes at most one group_by field. Nothing was counted.")
        if share and len(groups) > 1:
            raise JiraCallRefusedError("share_of takes at most one group_by field. Nothing was counted.")
        if share and words_in is JiraTermPlace.COMMENTS:
            raise JiraCallRefusedError(
                "Nothing was counted: a share cannot be given for words in comments, since Jira's search there is "
                "approximate."
            )
        values = [leave_out] if isinstance(leave_out, str) else [str(value) for value in leave_out or []]
        return cls(
            groups=groups, share=share, summed=summed, leave_out=[value.strip() for value in values if value.strip()]
        )

    def narrowed_to(self, sprints: Annotated[JiraSprintField | None, "Only the sprints that count"]) -> Self:
        """The same with the sprints the condition asks for, which is known only once it is written."""
        if sprints is None:
            return self
        groups = [sprints if isinstance(field, JiraSprintField) else field for field in self.groups]
        return self.model_copy(update={"groups": groups})

    @property
    def extra_fields(self) -> list[JiraExtraField]:
        found = [field for field in self.fields if isinstance(field, JiraExtraField)]
        return [*found, *([self.summed] if self.summed else [])]

    @property
    def by_sprint(self) -> bool:
        return any(isinstance(field, JiraSprintField) for field in self.fields)

    @property
    def fields(self) -> list[JiraFieldName | JiraExtraField]:
        return list(dict.fromkeys([*self.groups, *([self.share.field] if self.share else [])]))

    @property
    def ticket_fields(self) -> list[JiraTicketField]:
        """What Jira has to load. Always the status: every count says how many are done. Tickets without an epic are
        listed by their types."""
        loaded = [field.ticket_field for field in self.fields]
        types = [JiraTicketField.ISSUE_TYPE] if JiraFieldName.EPIC in self.groups else []
        return list(dict.fromkeys([JiraTicketField.STATUS, *(field for field in loaded if field), *types]))

    @property
    def asks_who_changed(self) -> bool:
        return JiraFieldName.CHANGED_BY in self.fields

    @property
    def asked_status(self) -> str | None:
        """The one status whose share is wanted: there may be other finished statuses beside it."""
        return self.share.value if self.share and self.share.field is JiraFieldName.STATUS else None

    def left_out(
        self,
        field: Annotated[JiraFieldName | JiraExtraField, "The field of a group"],
        there: Annotated[Collection[str], "Its values"],
    ) -> dict[str, set[str]]:
        """The values that each part of `leave_out` means, as Jira writes them. A sprint is given by its name, while its
        value also says whether it runs. Parts that mean none are missing."""
        found = {
            name: {value for value in there if value.casefold().startswith(name.casefold().rstrip("*"))}
            if name.endswith("*")
            else field.spelled(name, list(there))
            for name in self.leave_out
        }
        return {name: values for name, values in found.items() if values}

    def about_left_out(
        self,
        meant: Annotated[Collection[str], "The parts of `leave_out` that mean a value"],
        in_totals: Annotated[bool, "Whether numbers beside the rows still include them"],
    ) -> list[str]:
        """What was left out, and names nothing fits. Leaving out a value takes away its row, never its tickets."""
        gone = [name for name in self.leave_out if name in meant]
        nowhere = [name for name in self.leave_out if name not in meant]
        only_rows = " Only the rows are missing: every total still includes these tickets." if in_totals else ""
        return [
            *([f"Left out of the values: {', '.join(gone)}.{only_rows}"] if gone else []),
            *([f"Nothing to leave out, as no ticket has it: {', '.join(nowhere)}."] if nowhere else []),
        ]

    def refuse_what_the_profile_settles(
        self, profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"]
    ) -> None:
        """Every ticket is on the one side the profile sees, which a number per side would sell as a finding. So would
        the share of one finished status: often it is the only one in use, and all tickets have it. How many tickets
        have each status is still a sensible question."""
        if profile.side is None:
            return
        if self.share and self.share.field in (JiraFieldName.OPEN_OR_DONE, JiraFieldName.STATUS):
            raise JiraCallRefusedError(
                f"No share is given: only {profile.side} tickets are visible to this profile, so a share by "
                f"{self.share.field} would mislead. Tell the user so. The tickets can still be counted without a share."
            )
        of_status = [JiraFieldName.STATUS] if profile.only_status else []
        field = next((field for field in self.groups if field in (JiraFieldName.OPEN_OR_DONE, *of_status)), None)
        if field is None:
            return
        by_name = field is JiraFieldName.STATUS
        seen = f"tickets with the status {profile.only_status}" if by_name else f"{profile.side} tickets"
        raise JiraCallRefusedError(
            f"Nothing was counted by {field}: only {seen} are visible to this profile, so it would say nothing. Tell "
            f"the user so. The tickets can still be counted without {field}."
        )

    def refuse_share_of_a_part(
        self,
        condition: Annotated[str, "The condition that selects the tickets"],
        profile: Annotated[JiraProfileFilter, "The profile's fixed filter, which the user did not write"],
    ) -> None:
        """The share of bugs among bugs is always 100 %: the condition must select the whole. Asked before the search,
        this spares it. Nobody in the chat can change the profile's filter, so there is no advice to leave it out."""
        if self.share is None:
            return
        if self._share_is_settled_by(profile.text, picked=True):
            raise JiraCallRefusedError(
                f"No share is given: the fixed filter of this profile itself selects by {self.share.field}, so it "
                "would be a share of a part. Tell the user so. The tickets can still be counted without a share."
            )
        if self._share_is_settled_by(condition, picked=False):
            raise JiraCallRefusedError(
                f"No share is given: the condition itself selects by {self.share.field}, so it would be a share of a "
                f"part. Ask again with the whole in the request, without {self.share.field}."
            )

    def refuse_share_of_a_person_asked_for(
        self,
        assignee: Annotated[str | None, "The name in the argument of the call, if any"],
        reporter: Annotated[str | None, "The name in the argument of the call, if any"],
        changed_by: Annotated[str | None, "The name in the argument of the call, if any"],
    ) -> None:
        """Anna's share among the tickets of Anna is always 100 %."""
        named = {
            JiraFieldName.ASSIGNEE: assignee,
            JiraFieldName.REPORTER: reporter,
            JiraFieldName.CHANGED_BY: changed_by,
        }
        if self.share is not None and named.get(self.share.field):
            raise JiraCallRefusedError(
                f"No share is given: the argument {self.share.field} already selects the tickets of this person, so it "
                f"would be a share of a part. Ask again without the argument {self.share.field}."
            )

    def _share_is_settled_by(self, selection: str, picked: bool) -> bool:
        """One status among tickets selected by their category is still a sensible question."""
        field = self.share.field
        if isinstance(field, JiraExtraField):
            return field.is_named_in(selection, picked)
        if field is JiraFieldName.OPEN_OR_DONE:
            return JiraFieldName.selects_by_status(selection)
        return field in (JiraFieldName.picked_by(selection) if picked else JiraFieldName.selected_by(selection))
