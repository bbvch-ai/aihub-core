from datetime import datetime
from typing import Annotated, Any, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_field_change import JiraFieldChange
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp

_BOARD_ORDER = "Rank"


class JiraHistoryEntry(BaseModel):
    """What one person changed in a ticket at one moment, possibly in several fields at once."""

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="Jira's id of the entry; a higher id is not always a later change.")]
    created: Annotated[datetime, Field(description="When, in the time zone of the account's Jira profile.")]
    author: Annotated[JiraPerson | None, Field(description="Who; None for a change without an author.")] = None
    changes: Annotated[list[JiraFieldChange], Field(description="The fields changed, in Jira's order.")]

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any], "One entry of a ticket's history, all its items together"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
    ) -> Self:
        """Without the ``Rank`` items, which only say that a card was moved on a board."""
        return cls(
            id=str(answer["id"]),
            created=JiraTimestamp.in_zone(answer["created"], zone),
            author=JiraPerson.from_answer(answer.get("author")),
            changes=[JiraFieldChange.from_answer(item) for item in answer["items"] if item["field"] != _BOARD_ORDER],
        )

    @classmethod
    def newest_first(
        cls,
        answers: Annotated[list[dict[str, Any]], "A ticket's history entries in any order"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
        field: Annotated[JiraTicketField | None, "Keep only changes of this field; None keeps every field"] = None,
    ) -> list[Self]:
        """Sorted by time, not by id: Jira's ids are not in the order of time. An entry with nothing left is dropped."""
        entries = [cls.from_answer(answer, zone)._limited_to(field) for answer in answers]
        kept = [entry for entry in entries if entry.changes]
        return sorted(kept, key=lambda entry: (entry.created, int(entry.id)), reverse=True)

    def _limited_to(self, field: JiraTicketField | None) -> Self:
        if field is None:
            return self
        return self.model_copy(update={"changes": [change for change in self.changes if change.ticket_field is field]})
