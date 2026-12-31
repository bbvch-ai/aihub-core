from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField

_QUOTES = "'\""
_STATUS_FIELDS = (JiraFieldName.STATUS, JiraFieldName.OPEN_OR_DONE)


class JiraShareOf(BaseModel):
    """The part whose share is wanted, e.g. type=Bug."""

    model_config = ConfigDict(frozen=True)

    field: Annotated[
        JiraFieldName | JiraSprintField | JiraExtraField, Field(description="The field the part is told by.")
    ]
    value: Annotated[str, Field(description="Its value, as the model wrote it.")]

    @classmethod
    def from_argument(
        cls,
        share_of: Annotated[str | Sequence[str] | None, "`field=value`"],
        extra: Annotated[JiraExtraFields, "The fields beside those every Jira has"],
    ) -> Self | None:
        given = [share_of] if isinstance(share_of, str) else [str(part) for part in share_of or []]
        written = next((part.strip() for part in given if part.strip()), None)
        if written is None:
            return None
        name, _, value = written.partition("=")
        name, excludes = name.strip().removesuffix("!").strip(), name.strip().endswith("!")
        value = value.strip().strip(_QUOTES).strip()
        if not name or not value or len(given) > 1:
            raise JiraCallRefusedError("share_of is one field=value, e.g. type=Bug. Nothing was counted.")
        field = JiraFieldName.share_field(name, extra)
        side = JiraFieldName.side(value)
        if excludes:
            advice = " For all tickets that are not done, use open_or_done=open."
            raise JiraCallRefusedError(
                "share_of is written field=value; it cannot leave a value out with !=. Nothing was counted."
                f"{advice if field in _STATUS_FIELDS and side == 'done' else ''}"
            )
        if field is not JiraFieldName.OPEN_OR_DONE:
            return cls(field=field, value=value)
        if side is None and value.lower() != "unknown":
            raise JiraCallRefusedError("share_of open_or_done can only be open, done or unknown. Nothing was counted.")
        return cls(field=field, value=side or "unknown")
