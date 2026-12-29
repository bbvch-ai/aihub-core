from typing import Annotated, Any, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField

_FIELD_OF_HISTORY_NAME = {"Fix Version": JiraTicketField.FIX_VERSIONS, "Component": JiraTicketField.COMPONENTS}


class JiraFieldChange(BaseModel):
    """What one history entry did to one field."""

    LONGEST_SHOWN_VALUE: ClassVar[int] = 200

    model_config = ConfigDict(frozen=True)

    field: Annotated[str, Field(description="The field as the history names it, e.g. Fix Version.")]
    ticket_field: Annotated[
        JiraTicketField | None,
        Field(description="The same field, or None for one that cannot be asked for, e.g. Link."),
    ] = None
    old: Annotated[str, Field(description="The value before as text; empty when there was none.")] = ""
    new: Annotated[str, Field(description="The value after as text; empty when there is none.")] = ""
    old_id: Annotated[str | None, Field(description="Jira's id of the value before, e.g. of a status.")] = None
    new_id: Annotated[str | None, Field(description="Jira's id of the value after.")] = None

    @classmethod
    def from_answer(cls, item: Annotated[dict[str, Any], "One item of a history entry"]) -> Self:
        return cls(
            field=item["field"],
            ticket_field=cls._ticket_field(item),
            old=item.get("fromString") or "",
            new=item.get("toString") or "",
            old_id=item.get("from") or None,
            new_id=item.get("to") or None,
        )

    @property
    def text(self) -> str:
        """``status: To Do → Done``. A long value, such as a description, is not repeated: the change is only named."""
        if max(len(self.old), len(self.new)) > self.LONGEST_SHOWN_VALUE:
            return f"{self.field}: changed"
        return f"{self.field}: {self.old or '(empty)'} → {self.new or '(empty)'}"

    @staticmethod
    def _ticket_field(item: dict[str, Any]) -> JiraTicketField | None:
        """Cloud gives the field's id, Data Center only a name, which a custom field may share with a field of
        Jira's own."""
        if item.get("fieldtype") == "custom":
            return None
        name = item.get("fieldId") or item["field"]
        if name in _FIELD_OF_HISTORY_NAME:
            return _FIELD_OF_HISTORY_NAME[name]
        return JiraTicketField(name) if name in JiraTicketField and JiraTicketField(name).has_history else None
