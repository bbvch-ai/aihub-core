from collections import Counter
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraCustomFieldKind, JiraSearchSession, JiraTooManyTicketsError

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_refused_value import JiraRefusedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField

_KEY = "agent.jira_agent.messages"
_WITH_NAMES = {
    JiraFieldName.TYPE,
    JiraFieldName.STATUS,
    JiraFieldName.PRIORITY,
    JiraFieldName.RESOLUTION,
    JiraFieldName.LABEL,
    JiraFieldName.COMPONENT,
    JiraFieldName.FIX_VERSION,
}


class JiraValuesThere(BaseModel):
    """The values a field has in the tickets the profile sees, for whoever named one that Jira does not know. Jira
    itself lists none, and would name those of other projects."""

    MOST_NAMED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    field: Annotated[JiraFieldName | JiraExtraField | None, Field(description="None if it has no names to choose.")]
    names: Annotated[list[str], Field(description="Sprints by time, others by how many tickets have them.")] = []

    @classmethod
    async def of(
        cls,
        clause: Annotated[JiraConditionClause, "The clause Jira refused"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
        profile_filter: Annotated[str, "The profile's fixed filter: nothing outside it is named"],
        session: Annotated[JiraSearchSession, "A signed-in session"],
        limit: Annotated[int, "The most tickets read; none are named above it"],
    ) -> "JiraValuesThere":
        field = cls._field(clause, extra)
        if field is None:
            return cls(field=None)
        custom = field.fields if isinstance(field, JiraExtraField) else []
        try:
            tickets = await session.overviews(
                [profile_filter],
                [field.ticket_field] if field.ticket_field else [],
                limit=limit,
                custom_fields=custom,
            )
        except JiraTooManyTicketsError:
            return cls(field=field)
        if isinstance(field, JiraSprintField):
            return cls(field=field, names=field.order(tickets))
        times = Counter(name for found in field.values_of(tickets) for name in found)
        return cls(field=field, names=sorted(times, key=lambda name: (-times[name], name)))

    def refusal_of(
        self,
        refused: Annotated[JiraRefusedValue, "What Jira refused and the query then left out"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> JiraCallRefusedError:
        name, value = self._words_of(refused, self.field), " ".join(refused.value.split())
        sentence = self._not_accepted(refused, self.field, t)
        listed = self._listed
        if listed:
            sentence = f"{sentence} {t(f'{_KEY}.values_there', values=listed)}"
        there = f" Values in the tickets this profile sees: {listed}." if listed else ""
        advice = (
            f" To see them all, call count_tickets with group_by {self.field}."
            if self.field and len(self.names) not in range(1, self.MOST_NAMED + 1)
            else ""
        )
        what = f'{name} "{value}"' if value else f"the condition on {name}"
        return JiraCallRefusedError.from_reply(
            JiraErrorReply(message=sentence, reason=RefusalReason.UNKNOWN_VALUE, detail=""),
            f"Nothing was selected: Jira did not accept {what}, and without it other tickets would be counted "
            f"than asked for.{there}{advice} Call again with a value there is, or tell the user.",
        )

    @classmethod
    def sentence_on(
        cls,
        refused: Annotated[JiraRefusedValue, "What Jira refused"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> str:
        """For a result that was found with something else in its place."""
        return cls._not_accepted(refused, cls._field(refused.clause, extra), t)

    @classmethod
    def _not_accepted(
        cls, refused: JiraRefusedValue, field: JiraFieldName | JiraExtraField | None, t: LocaleHandler
    ) -> str:
        key = "value" if refused.value else "condition"
        value = " ".join(refused.value.split())
        return t(f"{_KEY}.{key}_not_accepted", field=cls._words_of(refused, field), value=value)

    @staticmethod
    def _words_of(refused: JiraRefusedValue, field: JiraFieldName | JiraExtraField | None) -> str:
        return refused.clause.field if field is None else field.words

    @property
    def _listed(self) -> str:
        more = f" (+{len(self.names) - self.MOST_NAMED})" if len(self.names) > self.MOST_NAMED else ""
        return f"{', '.join(self.names[: self.MOST_NAMED])}{more}"

    @staticmethod
    def _field(clause: JiraConditionClause, extra: JiraExtraFields) -> JiraFieldName | JiraExtraField | None:
        own = next((field for field in extra.every if field.is_named_by(clause)), None)
        if own is not None:
            return own if own.kind in (JiraCustomFieldKind.SPRINT, JiraCustomFieldKind.OPTION) else None
        field = JiraFieldName.of_clause(clause)
        return field if field in _WITH_NAMES else None
