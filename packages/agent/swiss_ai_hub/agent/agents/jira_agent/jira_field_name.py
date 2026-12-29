import re
from collections.abc import Callable, Sequence
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Self

from swiss_ai_hub.core.jira import JiraPerson, JiraTicketField, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels

_SEPARATORS = re.compile(r"[\s\-/]+")


class JiraFieldName(StrEnum):
    """A field as the tools name it: what may be asked of it, what Jira has to load for it, and its values in a
    ticket."""

    PROJECT = "project"
    TYPE = "type"
    STATUS = "status"
    OPEN_OR_DONE = "open_or_done"
    PRIORITY = "priority"
    RESOLUTION = "resolution"
    LABEL = "label"
    COMPONENT = "component"
    FIX_VERSION = "fix_version"
    ASSIGNEE = "assignee"
    REPORTER = "reporter"
    CHANGED_BY = "changed_by"
    MONTH_CREATED = "month_created"
    MONTH_RESOLVED = "month_resolved"
    CREATED = "created"
    UPDATED = "updated"
    RESOLVED = "resolved"
    DUE = "due"
    TITLE = "title"
    DESCRIPTION = "description"
    EPIC = "epic"
    PARENT = "parent"
    RANK = "rank"

    @classmethod
    def groups(
        cls,
        asked: Annotated[Sequence[str] | str | None, "The argument group_by"],
        extra: Annotated[JiraExtraFields | None, "The fields beside those here"] = None,
    ) -> list[Self | JiraExtraField]:
        groups = cls._named(cls._as_list(asked), "group_by", _GROUPS, extra=extra)
        if len(groups) > 2:
            raise JiraCallRefusedError("group_by takes at most 2 fields. Make one call per pair. Nothing was read.")
        return groups

    @classmethod
    def every_name(cls) -> set[str]:
        """The names a tool has for these fields, `labels` as well as `label`: an administrator's field called the same
        cannot have the name too."""
        return {name for field in cls for name in (field.value, field.column.replace(" ", "_"))}

    @classmethod
    def is_taken(cls, name: Annotated[str, "The name of a field as an administrator wrote it"]) -> bool:
        return cls._plain(name) in cls.every_name()

    @classmethod
    def columns(
        cls,
        asked: Annotated[Sequence[str] | str | None, "The argument columns"],
        extra: Annotated[JiraExtraFields | None, "The fields beside those here"] = None,
    ) -> list[Self | JiraExtraField]:
        """Without those every row shows anyway."""
        wanted = [name for name in cls._as_list(asked) if cls._plain(name) not in _ALWAYS_SHOWN]
        return cls._named(wanted, "columns", _COLUMNS, extra=extra)

    @classmethod
    def sorting(cls, asked: Annotated[str | None, "The argument sort_by"]) -> Self | None:
        """A date, or the backlog order, which only Jira knows."""
        return next(iter(cls._named(cls._as_list(asked), "sort_by", _SORTS)), None)

    @classmethod
    def share_field(
        cls,
        asked: Annotated[str, "What stands before the = in share_of"],
        extra: Annotated[JiraExtraFields | None, "The fields beside those here"] = None,
    ) -> Self | JiraExtraField:
        return cls._named([asked], "share_of", _GROUPS, extra=extra)[0]

    @classmethod
    def change_field(cls, asked: Annotated[str, "What stands before the = in change"]) -> Self:
        return cls._named([asked], "change", CHANGEABLE, also=("any",))[0]

    @classmethod
    def selected_by(cls, condition: Annotated[str, "A JQL condition"]) -> set[Self]:
        """The fields the condition names anywhere, also under NOT."""
        fields = {clause.field for clause in JiraCondition.read(condition).clauses}
        return {_OF_CLAUSE[field] for field in fields if field in _OF_CLAUSE}

    @classmethod
    def selects_by_status(cls, condition: Annotated[str, "A JQL condition"]) -> bool:
        return not cls.selected_by(condition).isdisjoint({cls.STATUS, cls.OPEN_OR_DONE})

    @classmethod
    def side(cls, value: Annotated[str, "A value of open_or_done as a model writes it, e.g. closed"]) -> str | None:
        """`open`, `done`, or None for anything else."""
        plain = cls._plain(value)
        if plain in _DONE:
            return "done"
        return "open" if plain in _OPEN else None

    @property
    def ticket_field(self) -> JiraTicketField | None:
        """What Jira has to load; None when the key or the change history already says it."""
        return _LOADED.get(self)

    @property
    def words(self) -> str:
        return self.value.replace("_", " ")

    @property
    def plural(self) -> str | None:
        """The word for several values, only for a field of which a ticket can have several."""
        return _SEVERAL.get(self)

    @property
    def column(self) -> str:
        """The name in `columns` and above the column."""
        return self.plural or self.words

    @property
    def missing(self) -> str:
        """A ticket without a value is "Without a fix version"."""
        article = "an" if self.value[0] in "aeiou" else "a"
        return _WITHOUT.get(self, f"{article} {self.words}")

    def values_of(
        self, tickets: Annotated[Sequence[JiraTicketOverview], "All tickets of the result"]
    ) -> list[list[str]]:
        """The values of each ticket, in the same order. All tickets at once, as two people can have one name."""
        if self not in _PEOPLE:
            return [_VALUES[self](ticket) for ticket in tickets]
        people = [_PEOPLE[self](ticket) for ticket in tickets]
        labels = JiraPersonLabels.of(person for found in people for person in found)
        return [list(dict.fromkeys(labels[person.id] for person in found)) for found in people]

    def cell(self, ticket: Annotated[JiraTicketOverview, "The ticket of the row"]) -> str:
        """A dash without a value; dates with the time."""
        if self in _DATES:
            moment = self.date_of(ticket)
            if moment is None:
                return "-"
            return f"{moment:%Y-%m-%d %H:%M}" if isinstance(moment, datetime) else f"{moment}"
        return ", ".join(self.values_of([ticket])[0]) or "-"

    def date_of(self, ticket: Annotated[JiraTicketOverview, "A ticket"]) -> datetime | date | None:
        return _DATES[self](ticket)

    def spelled(
        self,
        value: Annotated[str, "A value as a model writes it"],
        there: Annotated[Sequence[str], "The values there are"],
    ) -> set[str]:
        """The same value as Jira writes it, ignoring case; a version also without its v, if no other fits better; an
        epic also by its key or its title alone."""
        if self is JiraFieldName.EPIC:
            return {name for name in there if value.casefold() in (name.casefold(), *name.casefold().split(" ", 1))}
        same = {name for name in there if name.casefold() == value.casefold()}
        if same or self is not JiraFieldName.FIX_VERSION:
            return same
        return {name for name in there if self._without_v(name) == self._without_v(value)}

    @staticmethod
    def _without_v(version: str) -> str:
        return version.casefold().removeprefix("v")

    @staticmethod
    def _plain(name: str) -> str:
        return _SEPARATORS.sub("_", name.strip().lower())

    @staticmethod
    def _as_list(asked: Sequence[str] | str | None) -> list[str]:
        names = [asked] if isinstance(asked, str) else [str(name) for name in asked or []]
        return [name for name in names if name.strip()]

    @classmethod
    def _named(
        cls,
        asked: Sequence[str],
        argument: str,
        allowed: Sequence[Self],
        also: Sequence[str] = (),
        extra: JiraExtraFields | None = None,
    ) -> list[Self | JiraExtraField]:
        """In the singular or the plural, as every Jira has them, else a field the administrator named. Another
        spelling gets the list."""
        by_name = {name: field for field in allowed for name in (field.value, field.column.replace(" ", "_"))}
        found, wrong = [], []
        for name in asked:
            plain = cls._plain(name)
            if plain in by_name:
                found.append(by_name[plain])
            elif (more := extra.find(name) if extra else None) is not None:
                cls._refuse_story_points(more, argument, extra)
                found.append(more)
            else:
                wrong.append(plain or "empty")
        if wrong:
            valid = [*also, *cls._names_for(argument, allowed, extra)]
            raise JiraCallRefusedError(
                f"{argument} cannot be {', '.join(wrong)}. It can be: {', '.join(valid)}. Nothing was read."
            )
        return list(dict.fromkeys(found))

    @staticmethod
    def _names_for(argument: str, allowed: Sequence["JiraFieldName"], extra: JiraExtraFields | None) -> list[str]:
        if argument == "columns":
            names = [field.column.replace(" ", "_") for field in allowed]
            return [*names, *(field.name for field in extra.every)] if extra else names
        return [*allowed, *extra.group_names] if extra else list(allowed)

    @staticmethod
    def _refuse_story_points(field: JiraExtraField, argument: str, extra: JiraExtraFields) -> None:
        if field is extra.story_points and argument != "columns":
            raise JiraCallRefusedError(
                f"{argument} cannot be story_points. They are added up with sum_of story_points, alone or with one "
                "group_by field. Nothing was counted."
            )


_F = JiraFieldName
_DONE = {"done", "closed", "close", "resolved", "finished", "completed"}
_OPEN = {"open", "reopened", "reopen", "opened"}
_ALWAYS_SHOWN = {"key", "title", "summary", "type", "issue_type", "issuetype", "status", "open_or_done", "project"}
_GROUPS = [
    _F.PROJECT,
    _F.TYPE,
    _F.STATUS,
    _F.OPEN_OR_DONE,
    _F.PRIORITY,
    _F.RESOLUTION,
    _F.LABEL,
    _F.COMPONENT,
    _F.FIX_VERSION,
    _F.ASSIGNEE,
    _F.REPORTER,
    _F.CHANGED_BY,
    _F.MONTH_CREATED,
    _F.MONTH_RESOLVED,
    _F.EPIC,
]
_COLUMNS = [
    _F.PRIORITY,
    _F.RESOLUTION,
    _F.ASSIGNEE,
    _F.REPORTER,
    _F.LABEL,
    _F.COMPONENT,
    _F.FIX_VERSION,
    _F.CREATED,
    _F.UPDATED,
    _F.RESOLVED,
    _F.DUE,
    _F.PARENT,
]
CHANGEABLE = [
    _F.STATUS,
    _F.OPEN_OR_DONE,
    _F.RESOLUTION,
    _F.PRIORITY,
    _F.TYPE,
    _F.ASSIGNEE,
    _F.REPORTER,
    _F.FIX_VERSION,
    _F.COMPONENT,
    _F.LABEL,
    _F.DUE,
    _F.TITLE,
    _F.DESCRIPTION,
]
_OF_CLAUSE = {
    "project": _F.PROJECT,
    "issuetype": _F.TYPE,
    "type": _F.TYPE,
    "status": _F.STATUS,
    "statuscategory": _F.OPEN_OR_DONE,
    "priority": _F.PRIORITY,
    "resolution": _F.RESOLUTION,
    "labels": _F.LABEL,
    "component": _F.COMPONENT,
    "components": _F.COMPONENT,
    "fixversion": _F.FIX_VERSION,
    "fixversions": _F.FIX_VERSION,
    "assignee": _F.ASSIGNEE,
    "reporter": _F.REPORTER,
    "created": _F.MONTH_CREATED,
    "createddate": _F.MONTH_CREATED,
    "resolved": _F.MONTH_RESOLVED,
    "resolutiondate": _F.MONTH_RESOLVED,
    "parent": _F.EPIC,
    "epiclink": _F.EPIC,
}
_LOADED = {
    _F.TYPE: JiraTicketField.ISSUE_TYPE,
    _F.STATUS: JiraTicketField.STATUS,
    _F.OPEN_OR_DONE: JiraTicketField.STATUS,
    _F.PRIORITY: JiraTicketField.PRIORITY,
    _F.RESOLUTION: JiraTicketField.RESOLUTION,
    _F.LABEL: JiraTicketField.LABELS,
    _F.COMPONENT: JiraTicketField.COMPONENTS,
    _F.FIX_VERSION: JiraTicketField.FIX_VERSIONS,
    _F.ASSIGNEE: JiraTicketField.ASSIGNEE,
    _F.REPORTER: JiraTicketField.REPORTER,
    _F.MONTH_CREATED: JiraTicketField.CREATED,
    _F.MONTH_RESOLVED: JiraTicketField.RESOLVED,
    _F.CREATED: JiraTicketField.CREATED,
    _F.UPDATED: JiraTicketField.UPDATED,
    _F.RESOLVED: JiraTicketField.RESOLVED,
    _F.DUE: JiraTicketField.DUE,
    _F.TITLE: JiraTicketField.SUMMARY,
    _F.DESCRIPTION: JiraTicketField.DESCRIPTION,
    _F.EPIC: JiraTicketField.PARENT,
    _F.PARENT: JiraTicketField.PARENT,
}
_SEVERAL = {_F.LABEL: "labels", _F.COMPONENT: "components", _F.FIX_VERSION: "fix versions"}
_WITHOUT = {
    _F.CHANGED_BY: "a named author of the change",
    _F.MONTH_CREATED: "a date of creation",
    _F.MONTH_RESOLVED: "a date of resolution",
    _F.EPIC: "an epic that Jira shows this account",
}
_EPIC_LEVEL = 1
_SIDES = {True: "done", False: "open", None: "unknown"}
_VALUES: dict[JiraFieldName, Callable[[JiraTicketOverview], list[str]]] = {
    _F.PROJECT: lambda ticket: [ticket.project],
    _F.TYPE: lambda ticket: [ticket.issue_type] if ticket.issue_type else [],
    _F.STATUS: lambda ticket: [ticket.status.name] if ticket.status else [],
    _F.OPEN_OR_DONE: lambda ticket: [_SIDES[ticket.done]],
    _F.PRIORITY: lambda ticket: [ticket.priority] if ticket.priority else [],
    _F.RESOLUTION: lambda ticket: [ticket.resolution] if ticket.resolution else [],
    _F.LABEL: lambda ticket: list(dict.fromkeys(ticket.labels)),
    _F.COMPONENT: lambda ticket: list(dict.fromkeys(ticket.components)),
    _F.FIX_VERSION: lambda ticket: list(dict.fromkeys(ticket.fix_versions)),
    _F.MONTH_CREATED: lambda ticket: [f"{ticket.created:%Y-%m}"] if ticket.created else [],
    _F.MONTH_RESOLVED: lambda ticket: [f"{ticket.resolved:%Y-%m}"] if ticket.resolved else [],
    _F.EPIC: lambda ticket: (
        [" ".join(f"{ticket.parent.key} {ticket.parent.summary}".split())]
        if ticket.parent is not None and ticket.parent.level == _EPIC_LEVEL
        else []
    ),
    _F.PARENT: lambda ticket: (
        [" ".join(f"{ticket.parent.key} {ticket.parent.summary}".split())] if ticket.parent is not None else []
    ),
}
_PEOPLE: dict[JiraFieldName, Callable[[JiraTicketOverview], list[JiraPerson]]] = {
    _F.ASSIGNEE: lambda ticket: [ticket.assignee] if ticket.assignee else [],
    _F.REPORTER: lambda ticket: [ticket.reporter] if ticket.reporter else [],
    _F.CHANGED_BY: lambda ticket: [entry.author for entry in ticket.history if entry.author],
}
_DATES: dict[JiraFieldName, Callable[[JiraTicketOverview], datetime | date | None]] = {
    _F.CREATED: lambda ticket: ticket.created,
    _F.UPDATED: lambda ticket: ticket.updated,
    _F.RESOLVED: lambda ticket: ticket.resolved,
    _F.DUE: lambda ticket: ticket.due,
}
_SORTS = [*_DATES, _F.RANK]
