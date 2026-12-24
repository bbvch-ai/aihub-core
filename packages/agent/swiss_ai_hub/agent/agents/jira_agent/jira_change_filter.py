from collections.abc import Sequence
from datetime import date, timedelta
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import (
    JiraFieldChange,
    JiraHistoryEntry,
    JiraStatus,
    JiraTicketField,
    JiraTicketOverview,
)

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import CHANGEABLE, JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels

_ANY = "any"
_ANY_SPELLINGS = {_ANY, "all", "anything", "*"}
_STATUS_FIELDS = (JiraFieldName.STATUS, JiraFieldName.OPEN_OR_DONE)
_PEOPLE = (JiraFieldName.ASSIGNEE, JiraFieldName.REPORTER)
_KNOWN_ONLY_AS_CHANGED = (JiraFieldName.LABEL, JiraFieldName.DUE, JiraFieldName.TITLE, JiraFieldName.DESCRIPTION)
_LISTED = {field.ticket_field for field in CHANGEABLE}
_QUOTES = "'\""
_MOST_VALUES = 40


class JiraChangeFilter(BaseModel):
    """Selects tickets by a past change: what was changed, by whom and when. All of it must fit one and the same
    change, and the person is looked for in the change history, as whoever closed a ticket may never have been its
    assignee."""

    NEEDS_CHANGE: ClassVar[str] = (
        "Nothing was selected: changed_by, change_since, change_until and the group changed_by need change. Say which "
        'change: "open_or_done=done" for closed, "status=In Progress", "assignee", or "any" for any change.'
    )
    NAMES_TODAYS_STATUS: ClassVar[str] = (
        "Nothing was selected: a status in the request means the status of today, so tickets changed back later would "
        "be lost. Call again without the status in the request; the result says how many are done today."
    )

    MISSES_CHANGED_BACK: ClassVar[str] = "It selects by the status of today, so tickets changed back later are missing."

    model_config = ConfigDict(frozen=True)

    field: Annotated[JiraFieldName | Literal["any"], Field(description="What was changed.")]
    value: Annotated[str | None, Field(description="The new value; None for any.")] = None
    person: Annotated[str | None, Field(description="The name of who made the change, or a part of it.")] = None
    first_day: Annotated[date | None, Field(description="In the time zone of the account.")] = None
    last_day: Annotated[date | None, Field(description="In the time zone of the account; included.")] = None

    @classmethod
    def from_arguments(
        cls,
        change: Annotated[str | Sequence[str] | None, "`field` or `field=new value`"],
        changed_by: str | None = None,
        change_since: str | None = None,
        change_until: str | None = None,
        grouped_by_person: Annotated[bool, "Whether the numbers are asked per person who made the change"] = False,
    ) -> Self | None:
        """None for a call that does not ask about changes."""
        written = cls._single(change)
        person = (changed_by or "").strip().strip(_QUOTES).strip() or None
        first, last = cls._day(change_since, "change_since"), cls._day(change_until, "change_until")
        if not written:
            if person or first or last or grouped_by_person:
                raise JiraCallRefusedError(cls.NEEDS_CHANGE)
            return None
        if first and last and first > last:
            raise JiraCallRefusedError("change_since is after change_until. Nothing was read.")
        field, value = cls._what(written)
        return cls(field=field, value=value, person=person, first_day=first, last_day=last)

    @property
    def loads(self) -> JiraTicketField | Literal["any"]:
        """The changes Jira has to hand out."""
        return _ANY if self.field == _ANY else self.field.ticket_field

    @property
    def date_clauses(self) -> list[str]:
        """Leaves out of the search what cannot have changed in the period: a changed ticket was also updated. One day
        more on each side, since Jira's `updated` can be a moment older than the last change."""
        clauses = []
        if self.first_day and self.first_day > date.min:
            clauses.append(f'updated >= "{self.first_day - timedelta(days=1)}"')
        if self.last_day and self.last_day < date.max:
            clauses.append(f'created <= "{self.last_day + timedelta(days=1)}"')
        return clauses

    @property
    def asked_status(self) -> str | None:
        """The status the change must lead to, when it names one: there may be other finished statuses beside it."""
        return self.value if self.field is JiraFieldName.STATUS else None

    def description(
        self,
        condition: Annotated[str, "The condition beside the change"],
        statuses: Annotated[Sequence[JiraStatus], "Jira's status list"],
    ) -> str:
        sentence = f"Only tickets with this change: {self._what_changed}, {self._period}."
        blind = self.value is None and self.field in (_ANY, *_STATUS_FIELDS)
        if blind and self._status_ids_today(condition, statuses) is not None:
            return f"{sentence} This does not tell who set that status."
        return sentence

    def clashes_with(
        self,
        condition: Annotated[str, "The condition beside the change"],
        statuses: Annotated[Sequence[JiraStatus], "Jira's status list"],
    ) -> bool:
        """Whether the condition asks for the same category today that the change leads to. Tickets changed back since
        would be missing. One of Jira's three categories is as good as the status itself: "done" and Done."""
        if self.field not in _STATUS_FIELDS or self.value is None:
            return False
        today = self._status_ids_today(condition, statuses) or set()
        categories = {status.category for status in statuses if self._leads_to(status)}
        there = {status.category for status in statuses if status.id in today and status.done is not None}
        return bool(there) and there <= categories

    def applied_to(
        self,
        tickets: Annotated[Sequence[JiraTicketOverview], "The selected tickets with their history loaded"],
        known: Annotated[JiraKnownValues, "The values Jira has"],
    ) -> list[JiraChangedTickets]:
        """One entry, or one for each person of that name: two people are never added up."""
        looked_at = None if self.first_day or self.last_day else len(tickets)
        if not tickets:
            return [JiraChangedTickets(tickets=[], looked_at=looked_at)]
        fitting = self._fitting(tickets, known)
        remarks = self._deleted_statuses(tickets, known.statuses)
        if self.person is None:
            return [JiraChangedTickets(tickets=fitting, looked_at=looked_at, remarks=remarks)]
        authors = {entry.author.id: entry.author for ticket in fitting for entry in ticket.history if entry.author}
        labels = JiraPersonLabels.of(authors.values())
        matched = sorted((labels[author.id], author.id) for author in authors.values() if author.matches(self.person))
        if not matched:
            nobody = self._nobody(sorted(author.name for author in authors.values() if author.name))
            return [
                JiraChangedTickets(tickets=[], looked_at=looked_at, nobody_matched=True, remarks=[nobody, *remarks])
            ]
        return [
            JiraChangedTickets(
                tickets=self._made_by(author_id, fitting), person=label, looked_at=looked_at, remarks=remarks
            )
            for label, author_id in matched
        ]

    @staticmethod
    def _single(change: str | Sequence[str] | None) -> str:
        """Models also give a list with one entry."""
        if change is None or isinstance(change, str):
            return (change or "").strip()
        if len(change) > 1:
            raise JiraCallRefusedError("change takes one field. Make one call per change. Nothing was read.")
        return str(change[0]).strip() if change else ""

    @staticmethod
    def _day(text: str | None, argument: str) -> date | None:
        if not text or not str(text).strip():
            return None
        try:
            return date.fromisoformat(str(text).strip())
        except ValueError:
            raise JiraCallRefusedError(f"{argument} is written YYYY-MM-DD. Nothing was read.") from None

    @classmethod
    def _what(cls, written: str) -> tuple[JiraFieldName | Literal["any"], str | None]:
        name, sign, value = written.partition("=")
        value = value.strip().strip(_QUOTES).strip() or None
        if not sign and (side := JiraFieldName.side(name)):
            return JiraFieldName.OPEN_OR_DONE, side
        field = _ANY if name.strip().lower() in _ANY_SPELLINGS else JiraFieldName.change_field(name)
        if value is None:
            return field, None
        if field in _PEOPLE:
            raise JiraCallRefusedError(
                f"change can only be {field}, without a name: tickets cannot be selected by who became the {field}. "
                "Tell the user so. Nothing was read."
            )
        if field in (*_KNOWN_ONLY_AS_CHANGED, _ANY):
            raise JiraCallRefusedError(f"change can only be {field}, without a new value. Nothing was read.")
        if field is JiraFieldName.OPEN_OR_DONE and (value := JiraFieldName.side(value)) is None:
            raise JiraCallRefusedError("change is open_or_done=done or open_or_done=open. Nothing was read.")
        return field, value

    @property
    def _what_changed(self) -> str:
        if self.field == _ANY:
            fields = [field.words for field in CHANGEABLE if field is not JiraFieldName.OPEN_OR_DONE]
            return f"any change of {', '.join(fields)}"
        if self.field is not JiraFieldName.OPEN_OR_DONE:
            return f"{self.field.words} changed" + (f" to {self.value}" if self.value else "")
        match self.value:
            case "done":
                return "closed (from a status that is not done to one that is)"
            case "open":
                return "reopened (from done to a status that is not)"
            case _:
                return "closed or reopened"

    @property
    def _period(self) -> str:
        """Says so when there is none, so that a period the model left out can be seen."""
        if self.first_day and self.last_day:
            return f"from {self.first_day} to {self.last_day}, both days included"
        if self.first_day:
            return f"since {self.first_day}, this day included"
        if self.last_day:
            return f"until {self.last_day}, this day included"
        return "in the whole history"

    def _leads_to(self, status: JiraStatus) -> bool:
        if self.field is JiraFieldName.OPEN_OR_DONE:
            return status.done is (self.value == "done")
        return status.name.casefold() == (self.value or "").casefold()

    @staticmethod
    def _status_ids_today(condition: str, statuses: Sequence[JiraStatus]) -> set[str] | None:
        """The statuses the condition selects by, or None when it says nothing plain about them."""
        selected = []
        for clause in JiraConditionClause.read(condition):
            if clause.field not in ("status", "statuscategory") or clause.about_the_past or not clause.values:
                continue
            names = {value.casefold() for value in clause.values}
            by_category = clause.field == "statuscategory"
            hit = {
                status.id
                for status in statuses
                if names
                & {
                    (text or "").casefold()
                    for text in ((status.category, status.category_name) if by_category else (status.name, status.id))
                }
            }
            selected.append({status.id for status in statuses} - hit if clause.excludes else hit)
        if not selected:
            return None
        alternatives = any(token.join == "or" for token in JiraJqlToken.scan(condition))
        return set.union(*selected) if alternatives else set.intersection(*selected)

    def _fitting(self, tickets: Sequence[JiraTicketOverview], known: JiraKnownValues) -> list[JiraTicketOverview]:
        """The tickets with at least one change that fits, their history cut down to those."""
        by_value = self.value is not None and self.field is not JiraFieldName.OPEN_OR_DONE
        values = self._values_meant(tickets, known) if by_value else set()
        status_ids = {status.id for status in known.statuses if status.name in values}
        done = {status.id: status.done for status in known.statuses}
        found = []
        for ticket in tickets:
            history = []
            for entry in filter(self._in_period, ticket.history):
                changes = [change for change in entry.changes if self._fits(change, values, status_ids, done)]
                if changes:
                    history.append(entry.model_copy(update={"changes": changes}))
            if history:
                found.append(ticket.model_copy(update={"loaded_history": history}))
        return found

    def _fits(
        self, change: JiraFieldChange, values: set[str], status_ids: set[str], done: dict[str, bool | None]
    ) -> bool:
        if self.field == _ANY:
            return change.ticket_field in _LISTED
        if change.ticket_field is not self.field.ticket_field:
            return False
        if self.field is JiraFieldName.OPEN_OR_DONE:
            turned = self._turned(done.get(change.old_id or ""), done.get(change.new_id or ""))
            return turned is not None and self.value in (None, turned)
        by_id = self.field is JiraFieldName.STATUS and change.new_id in status_ids
        return self.value is None or change.new in values or by_id

    @staticmethod
    def _turned(before: bool | None, after: bool | None) -> str | None:
        """From one finished status to another is neither closed nor reopened."""
        if after and not before:
            return "done"
        return "open" if before and after is False else None

    def _in_period(self, entry: JiraHistoryEntry) -> bool:
        day = entry.created.date()
        return (self.first_day or date.min) <= day <= (self.last_day or date.max)

    def _values_meant(self, tickets: Sequence[JiraTicketOverview], known: JiraKnownValues) -> set[str]:
        """The value as Jira writes it. One that nobody knows gets no number: "0 tickets" would be read as an answer."""
        seen = {
            change.new
            for ticket in tickets
            for entry in ticket.history
            for change in entry.changes
            if change.ticket_field is self.field.ticket_field and change.new
        }
        there = sorted({*seen, *known.names(self.field)})
        if meant := self.field.spelled(self.value, there):
            return meant
        advice = (
            " For every done status use change open_or_done=done, for a reopening open_or_done=open."
            if self.field is JiraFieldName.STATUS
            else ""
        )
        more = f" and {len(there) - _MOST_VALUES} more" if len(there) > _MOST_VALUES else ""
        raise JiraCallRefusedError(
            f"No number is given: no {self.field.words} {self.value} is known. The values there are: "
            f"{', '.join(there[:_MOST_VALUES]) or '(none)'}{more}.{advice}",
            RefusalReason.UNKNOWN_VALUE,
        )

    def _deleted_statuses(self, tickets: Sequence[JiraTicketOverview], statuses: Sequence[JiraStatus]) -> list[str]:
        if self.field is not JiraFieldName.OPEN_OR_DONE:
            return []
        there = {status.id for status in statuses}
        gone = {
            name
            for ticket in tickets
            for entry in filter(self._in_period, ticket.history)
            for change in entry.changes
            if change.ticket_field is JiraTicketField.STATUS
            for status_id, name in ((change.old_id, change.old), (change.new_id, change.new))
            if status_id and status_id not in there
        }
        if not gone:
            return []
        return [f"Jira no longer has the status {', '.join(sorted(gone))}; it counts as neither open nor done."]

    def _nobody(self, names: list[str]) -> str:
        """One text for a name nobody has and for a person who never did it: Jira does not tell them apart."""
        most = JiraKnownValues.MOST_NAMED
        more = f" and {len(names) - most} more" if len(names) > most else ""
        did = f"Those who did: {', '.join(names[:most])}{more}." if names else "Nobody else did either."
        return (
            f"Nobody whose name matches '{self.person}' made such a change. {did} Either the name is written "
            "differently in Jira, or this person made no such change."
        )

    @staticmethod
    def _made_by(author_id: str, tickets: Sequence[JiraTicketOverview]) -> list[JiraTicketOverview]:
        made = []
        for ticket in tickets:
            history = [entry for entry in ticket.history if entry.author and entry.author.id == author_id]
            if history:
                made.append(ticket.model_copy(update={"loaded_history": history}))
        return made
