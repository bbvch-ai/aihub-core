from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from swiss_ai_hub.core.jira import (
    JiraFieldChange,
    JiraHistoryEntry,
    JiraPerson,
    JiraRelatedTicket,
    JiraStatus,
    JiraTicketField,
    JiraTicketOverview,
)

_ZONE = ZoneInfo("Europe/Zurich")


class JiraTickets:
    """Made-up statuses, people, changes and tickets for the classes that count and compare without Jira."""

    TO_DO = JiraStatus(id="1", name="To Do", category="new", category_name="To Do")
    IN_PROGRESS = JiraStatus(id="2", name="In Progress", category="indeterminate", category_name="In Progress")
    DONE = JiraStatus(id="3", name="Done", category="done", category_name="Done")
    CLOSED = JiraStatus(id="4", name="Closed", category="done", category_name="Done")
    WONT_DO = JiraStatus(id="5", name="Won't do", category="done", category_name="Done")
    SECOND_DONE = JiraStatus(id="6", name="Done", category="done", category_name="Done")
    ODD = JiraStatus(id="7", name="Odd", category="undefined", category_name="No Category")
    STATUSES = [TO_DO, IN_PROGRESS, DONE, CLOSED, WONT_DO, SECOND_DONE, ODD]

    ANNA_MEIER = JiraPerson(id="acc-1", name="Anna Meier")
    ANNA_KELLER = JiraPerson(id="acc-2", name="Anna Keller")
    JAN = JiraPerson(id="acc-3", name="Jan Bär")
    JANA = JiraPerson(id="acc-4", name="Jana Noll")
    NAMELESS = JiraPerson(id="acc-5")

    @staticmethod
    def at(moment: str) -> datetime:
        return datetime.fromisoformat(moment).replace(tzinfo=_ZONE)

    @classmethod
    def ticket(cls, key: str, history: list[JiraHistoryEntry] | None = None, **values: Any) -> JiraTicketOverview:
        """Only the given fields count as loaded, named like the members of `JiraTicketField`."""
        loaded = {JiraTicketField[name.upper()]: value for name, value in values.items()}
        return JiraTicketOverview(id=f"id-{key}", key=key, values=loaded, loaded_history=history)

    @classmethod
    def tickets(cls, number: int, project: str = "ENG", first: int = 1, **values: Any) -> list[JiraTicketOverview]:
        return [cls.ticket(f"{project}-{index}", **values) for index in range(first, first + number)]

    @classmethod
    def parent(cls, key: str, title: str, level: int, here: bool = True) -> JiraRelatedTicket:
        return JiraRelatedTicket(relation="parent", key=key, summary=title, level=level, in_permitted_project=here)

    @classmethod
    def change(cls, field: str, old: str = "", new: str = "", **ids: str) -> JiraFieldChange:
        known = {"Link", "Comment", "Attachment", "Sprint"}
        return JiraFieldChange(
            field=field, ticket_field=None if field in known else JiraTicketField(field), old=old, new=new, **ids
        )

    @classmethod
    def moved(cls, old: JiraStatus, new: JiraStatus) -> JiraFieldChange:
        return cls.change("status", old.name, new.name, old_id=old.id, new_id=new.id)

    @classmethod
    def entry(cls, moment: str, author: JiraPerson | None, *changes: JiraFieldChange) -> JiraHistoryEntry:
        return JiraHistoryEntry(id="1", created=cls.at(moment), author=author, changes=list(changes))
