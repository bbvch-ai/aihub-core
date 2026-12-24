from collections.abc import Collection
from datetime import date, datetime
from typing import Annotated, Any, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_custom_field import JiraCustomField, JiraCustomFieldValue
from swiss_ai_hub.core.jira.jira_history_entry import JiraHistoryEntry
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_related_ticket import JiraRelatedTicket
from swiss_ai_hub.core.jira.jira_status import JiraStatus
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket
from swiss_ai_hub.core.jira.jira_ticket_field import JiraTicketField
from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp

JiraFieldValue = JiraStatus | JiraPerson | JiraRelatedTicket | datetime | date | list[str] | str | None


class JiraTicketOverview(BaseModel):
    """One ticket with only the fields a question needs, for selecting and counting many of them.

    Reading a field that was not loaded raises, so it can never be counted as "none". The error is no `JiraError`:
    it is a mistake in our code, not a failure of Jira.

    For use in memory only: read back from JSON, a title such as "2026-01-05" would become a date. Never put one into
    a run context or an event.
    """

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="Jira's id of the ticket, which a move to another project does not change.")]
    key: Annotated[str, Field(description="Issue key, e.g. ABC-123.")]
    url: Annotated[str, Field(description="Where a person opens the ticket.")] = ""
    values: Annotated[
        dict[JiraTicketField, JiraFieldValue],
        Field(description="The loaded fields. Read them through the properties, which know each one's type."),
    ] = {}
    custom_values: Annotated[
        dict[str, JiraCustomFieldValue],
        Field(description="The loaded custom fields by their id. Read them through `custom_value`."),
    ] = {}
    unreadable: Annotated[
        dict[str, str], Field(description="Why a loaded custom field could not be read on this ticket, by its id.")
    ] = {}
    loaded_history: Annotated[
        list[JiraHistoryEntry] | None, Field(description="The loaded changes; None when none were asked for.")
    ] = None

    @classmethod
    def from_search_hit(
        cls,
        hit: Annotated[dict[str, Any], "One issue of a REST v2 search"],
        fields: Annotated[Collection[JiraTicketField], "The fields the search asked for"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile, for every time"],
        permitted_projects: Annotated[Collection[str], "Keys of the projects tickets may be read from"],
        history: Annotated[list[JiraHistoryEntry] | None, "The loaded changes, newest first"] = None,
        custom_fields: Annotated[Collection[JiraCustomField], "The custom fields the search asked for"] = (),
    ) -> Self:
        found = hit.get("fields") or {}
        custom_values, unreadable = cls._read_custom(custom_fields, found, zone)
        return cls(
            id=str(hit["id"]),
            key=hit["key"],
            url=f"{JiraTicket.site_of(hit)}/browse/{hit['key']}",
            values={field: cls._read(field, found.get(field), zone, permitted_projects) for field in fields},
            custom_values=custom_values,
            unreadable=unreadable,
            loaded_history=history,
        )

    @property
    def project(self) -> str:
        return JiraTicket.project_of(self.key)

    @property
    def number(self) -> int:
        return int(self.key.rsplit("-", 1)[1])

    @property
    def summary(self) -> str:
        return self._loaded(JiraTicketField.SUMMARY)

    @property
    def description(self) -> str:
        """The raw text as Jira stores it, wiki markup included: a search with rendered text takes far longer."""
        return self._loaded(JiraTicketField.DESCRIPTION)

    @property
    def issue_type(self) -> str | None:
        return self._loaded(JiraTicketField.ISSUE_TYPE)

    @property
    def status(self) -> JiraStatus | None:
        return self._loaded(JiraTicketField.STATUS)

    @property
    def done(self) -> bool | None:
        """Whether the status is of the category done; None when Jira does not say. Needs the status."""
        return self.status.done if self.status else None

    @property
    def priority(self) -> str | None:
        return self._loaded(JiraTicketField.PRIORITY)

    @property
    def resolution(self) -> str | None:
        return self._loaded(JiraTicketField.RESOLUTION)

    @property
    def assignee(self) -> JiraPerson | None:
        return self._loaded(JiraTicketField.ASSIGNEE)

    @property
    def reporter(self) -> JiraPerson | None:
        return self._loaded(JiraTicketField.REPORTER)

    @property
    def labels(self) -> list[str]:
        return self._loaded(JiraTicketField.LABELS)

    @property
    def components(self) -> list[str]:
        return self._loaded(JiraTicketField.COMPONENTS)

    @property
    def fix_versions(self) -> list[str]:
        return self._loaded(JiraTicketField.FIX_VERSIONS)

    @property
    def created(self) -> datetime | None:
        return self._loaded(JiraTicketField.CREATED)

    @property
    def updated(self) -> datetime | None:
        return self._loaded(JiraTicketField.UPDATED)

    @property
    def resolved(self) -> datetime | None:
        return self._loaded(JiraTicketField.RESOLVED)

    @property
    def due(self) -> date | None:
        return self._loaded(JiraTicketField.DUE)

    @property
    def parent(self) -> JiraRelatedTicket | None:
        """An epic when its level is 1. A sub-task's parent is a story or task, and Jira does not say that one's
        epic. Data Center gives a parent to sub-tasks only."""
        return self._loaded(JiraTicketField.PARENT)

    @property
    def history(self) -> list[JiraHistoryEntry]:
        """The changes that were asked for, newest first; empty when the ticket has none."""
        if self.loaded_history is None:
            raise LookupError(f"The change history of {self.key} was not loaded.")
        return self.loaded_history

    def custom_value(self, field: Annotated[JiraCustomField, "A custom field that was loaded"]) -> JiraCustomFieldValue:
        """What `JiraCustomFieldKind` says for the field's kind. Empty also when the ticket's project does not use the
        field: Jira does not tell the two apart. A value that could not be read raises `JiraMalformedAnswerError`, so
        that no sum or group takes it for an empty one."""
        if not self.is_readable(field):
            raise JiraMalformedAnswerError(f"{self.key}: {self.unreadable[field.id]}")
        return self.custom_values[field.id]

    def is_readable(self, field: Annotated[JiraCustomField, "A custom field that was loaded"]) -> bool:
        """For a caller that only shows the value and can say that it could not be read."""
        if field.id not in self.custom_values and field.id not in self.unreadable:
            raise LookupError(f"The field {field.id} of {self.key} was not loaded.")
        return field.id not in self.unreadable

    @staticmethod
    def _read_custom(
        custom_fields: Collection[JiraCustomField], found: dict[str, Any], zone: ZoneInfo
    ) -> tuple[dict[str, JiraCustomFieldValue], dict[str, str]]:
        """The values, and the reason for each field that has none: one odd value must not take the rest of the ticket
        or other tickets with it."""
        values: dict[str, JiraCustomFieldValue] = {}
        unreadable: dict[str, str] = {}
        for field in custom_fields:
            try:
                values[field.id] = field.read(found.get(field.id), zone)
            except JiraMalformedAnswerError as malformed:
                unreadable[field.id] = str(malformed)
        return values, unreadable

    def _loaded(self, field: JiraTicketField) -> Any:
        if field not in self.values:
            raise LookupError(f"The field {field.value} of {self.key} was not loaded.")
        return self.values[field]

    @staticmethod
    def _read(
        field: JiraTicketField, value: Any, zone: ZoneInfo, permitted_projects: Collection[str]
    ) -> JiraFieldValue:
        match field:
            case JiraTicketField.SUMMARY | JiraTicketField.DESCRIPTION:
                return value if isinstance(value, str) else ""
            case JiraTicketField.STATUS:
                return JiraStatus.from_answer(value) if value else None
            case JiraTicketField.ASSIGNEE | JiraTicketField.REPORTER:
                return JiraPerson.from_answer(value)
            case JiraTicketField.LABELS:
                return sorted(value or [])
            case JiraTicketField.COMPONENTS | JiraTicketField.FIX_VERSIONS:
                return sorted(entry["name"] for entry in value or [])
            case JiraTicketField.CREATED | JiraTicketField.UPDATED | JiraTicketField.RESOLVED:
                return JiraTimestamp.in_zone(value, zone) if value else None
            case JiraTicketField.DUE:
                return date.fromisoformat(value) if value else None
            case JiraTicketField.PARENT:
                return JiraRelatedTicket.from_answer("parent", value, permitted_projects) if value else None
            case _:
                return (value or {}).get("name")
