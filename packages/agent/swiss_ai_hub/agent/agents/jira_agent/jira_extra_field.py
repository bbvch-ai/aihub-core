import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import (
    JiraCustomField,
    JiraCustomFieldKind,
    JiraMalformedAnswerError,
    JiraPerson,
    JiraTicketOverview,
)

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_condition import JiraCondition
from swiss_ai_hub.agent.agents.jira_agent.jira_condition_clause import JiraConditionClause
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels

_SPACES = re.compile(r"\s+")


class JiraExtraField(BaseModel):
    """Story points, or a field the administrator named. It answers what `JiraFieldName` answers for the fields every
    Jira has, so lists and counts treat both alike.

    One name can stand for several fields of Jira: two for story points, or one in each of two projects. Their values
    are never mixed up.
    """

    UNREADABLE: ClassVar[str] = "could not be read"
    LONGEST_TEXT: ClassVar[int] = 100

    model_config = ConfigDict(frozen=True)

    name: Annotated[str, Field(description="As the tools take it, e.g. story_points or Effort.")]
    fields: Annotated[list[JiraCustomField], Field(description="At least one, all of one kind.")]

    def __hash__(self) -> int:
        return hash(self.name)

    def __str__(self) -> str:
        return self.name

    @property
    def kind(self) -> JiraCustomFieldKind:
        return self.fields[0].kind

    @property
    def words(self) -> str:
        return self.name.replace("_", " ")

    @property
    def column(self) -> str:
        return self.words

    @property
    def plural(self) -> str:
        return f"values of {self.words}"

    @property
    def missing(self) -> str:
        return f"a value of {self.words}"

    @property
    def ticket_field(self) -> None:
        """It is loaded as a custom field."""
        return None

    @property
    def shows_times(self) -> bool:
        return self.kind == JiraCustomFieldKind.DATE

    def is_named_by(self, clause: Annotated[JiraConditionClause, "A clause of a condition"]) -> bool:
        return clause.field in self._names_in_jql

    def is_named_in(
        self,
        condition: Annotated[str, "A JQL condition"],
        picked: Annotated[bool, "Whether a clause that only leaves values out does not count"] = False,
    ) -> bool:
        clauses = JiraCondition.read(condition).clauses
        return any(self.is_named_by(clause) and not (picked and clause.excludes) for clause in clauses)

    def value_in(
        self,
        ticket: Annotated[JiraTicketOverview, "A ticket with the field loaded"],
        field: Annotated[JiraCustomField, "One of the fields"],
    ) -> Decimal | date | str | list | None:
        """For a number, a share or a group. One value that cannot be read fails the call: counted as missing, it would
        make a number wrong unnoticed."""
        try:
            return ticket.custom_value(field)
        except JiraMalformedAnswerError as unreadable:
            raise JiraCallRefusedError(
                f"No numbers by {self.name} are given, since they would be wrong: {unreadable}",
                RefusalReason.SOURCE_ANSWER_MALFORMED,
            ) from unreadable

    def values_of(
        self, tickets: Annotated[Sequence[JiraTicketOverview], "All tickets of the result"]
    ) -> list[list[str]]:
        """The values of each ticket to group by, dates by month."""
        read = [[(field, self.value_in(ticket, field)) for field in self.fields] for ticket in tickets]
        people = JiraPersonLabels.of(
            person for found in read for _, value in found for person in self._people_in(value)
        )
        return [
            list(
                dict.fromkeys(
                    f"{text}{self._owner(field)}" for field, value in found for text in self._groups_of(value, people)
                )
            )
            for found in read
        ]

    def cell(self, ticket: Annotated[JiraTicketOverview, "The ticket of the row"]) -> str:
        """On one line, a long text shortened."""
        return self._on_one_line(self.shown(ticket))

    def shown(self, ticket: Annotated[JiraTicketOverview, "A ticket with the field loaded"]) -> str:
        """The whole value, a dash without one."""
        texts = [(field, text) for field in self.fields if (text := self._text(ticket, field))]
        if len(texts) > 1:
            return ", ".join(f"{text} ({field.name})" for field, text in texts)
        return texts[0][1] if texts else "-"

    def spelled(
        self,
        value: Annotated[str, "A value as a model writes it"],
        there: Annotated[Sequence[str], "The values there are"],
    ) -> set[str]:
        """Ignoring case; with a field in each of two projects also without the project."""
        return {name for name in there if value.casefold() in self._spellings(name.casefold())}

    @property
    def _names_in_jql(self) -> set[str]:
        """As `JiraConditionClause` has them: small letters, no spaces."""
        return {_SPACES.sub("", name.lower()) for field in self.fields for name in (*field.names, field.id, field.jql)}

    def _spellings(self, name: str) -> tuple[str, ...]:
        return (name, name.rsplit(" (", 1)[0]) if len(self.fields) > 1 else (name,)

    def _owner(self, field: JiraCustomField) -> str:
        return f" ({field.project or field.name})" if len(self.fields) > 1 else ""

    def _text(self, ticket: JiraTicketOverview, field: JiraCustomField) -> str:
        if not ticket.is_readable(field):
            return self.UNREADABLE
        value = ticket.custom_value(field)
        match value:
            case None:
                return ""
            case datetime():
                return f"{value:%Y-%m-%d %H:%M}"
            case Decimal():
                return JiraNumberText.plain(value)
            case list():
                people = JiraPersonLabels.of(self._people_in(value))
                return ", ".join(people[entry.id] if isinstance(entry, JiraPerson) else entry for entry in value)
            case _:
                return str(value)

    @classmethod
    def _groups_of(cls, value: Decimal | date | str | list | None, people: dict[str, str]) -> list[str]:
        match value:
            case None:
                return []
            case Decimal():
                return [JiraNumberText.plain(value)]
            case date():
                return [f"{value:%Y-%m}"]
            case list():
                return [people[entry.id] if isinstance(entry, JiraPerson) else entry for entry in value]
            case _:
                return [text] if (text := cls._on_one_line(value)) else []

    @classmethod
    def _on_one_line(cls, value: str) -> str:
        text = " ".join(value.split())
        return text if len(text) <= cls.LONGEST_TEXT else f"{text[: cls.LONGEST_TEXT]}…"

    @staticmethod
    def _people_in(value: Decimal | date | str | list | None) -> list[JiraPerson]:
        return [entry for entry in value if isinstance(entry, JiraPerson)] if isinstance(value, list) else []
