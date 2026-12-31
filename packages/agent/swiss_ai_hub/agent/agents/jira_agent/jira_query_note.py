from collections.abc import Sequence
from typing import Annotated, ClassVar, Literal, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import NoticeSeverity
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.jira import JiraProject

from swiss_ai_hub.agent.agents.jira_agent.jira_project_clause import JiraProjectClause
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue

_KEY = "agent.jira_agent.messages"


class JiraQueryNote(BaseModel):
    """How the query read a value the user named differently from the request, said by the agent itself.

    The answer model sees only the final condition, and asked to say when the query dropped, narrowed or replaced
    something, it did so in none of 93 turns. Each note becomes one fixed sentence in the run's language, shown as a
    notice beside the answer or the refusal and kept on the stop event for a calling agent, and one fact in the answer
    prompt. Every sentence says how the query selected, never what the tickets are, so it stays true whatever they
    turn out to be.
    """

    INFORMING_KINDS: ClassVar[frozenset[str]] = frozenset({"project_word", "value_is_project", "exclusion_dropped"})

    kind: Annotated[
        Literal[
            "clause_dropped",
            "exclusion_dropped",
            "narrowed",
            "value_replaced",
            "value_moved",
            "value_is_project",
            "field_missing",
            "project_word",
            "issue_type_read",
        ],
        Field(description="What the query did with the values."),
    ]
    field: Annotated[str, Field(description="The field as Jira names it, e.g. component or issuetype.")]
    values: Annotated[list[str], Field(description="The values the user named that the query did not keep as such.")]
    used: Annotated[
        list[str], Field(description="What the query selected by instead: values, or project keys for a project.")
    ] = []
    others: Annotated[list[str], Field(description="The other issue types the projects list.")] = []
    how: Annotated[str, Field(description="The field and operator of the clause a moved value went to.")] = ""

    @classmethod
    def for_rejections(
        cls,
        rejections: Annotated[Sequence[JiraRejectedValue], "Values Jira rejected that the user named, in order"],
        condition: Annotated[str, "The condition Jira accepted"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[Self]:
        """One note per value the accepted condition no longer selects by. A value rejected again on a later attempt
        is read from its first clause, and a value Jira rejected is not also reported for a field it did not know."""
        notes: list[Self] = []
        for rejection in cls._first_of_each(rejections):
            note = cls._for_rejection(rejection, condition, projects)
            if note is None or note in notes:
                continue
            joined = next((kept for kept in notes if kept.joins(note)), None)
            if joined is None:
                notes.append(note)
            else:
                joined.values = list(dict.fromkeys([*joined.values, *note.values]))
        return notes

    @classmethod
    def for_word_readings(
        cls,
        clauses: Annotated[Sequence[JiraProjectClause], "Positive project clauses naming a project by a word"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[Self]:
        """One note per word, however often the attempts wrote it."""
        words: dict[str, str] = {}
        for clause in clauses:
            for word in clause.words:
                words.setdefault(word.casefold(), word)
        return [
            cls(kind="project_word", field="project", values=[word], used=JiraUnknownValue.project_keys(word, projects))
            for word in words.values()
        ]

    def joins(self, other: Annotated[Self, "A note made after this one"]) -> bool:
        """Values narrowed away from one clause are said once, together."""
        return (
            self.kind == other.kind == "narrowed"
            and self.field.casefold() == other.field.casefold()
            and self.used == other.used
        )

    @property
    def severity(self) -> NoticeSeverity:
        """A warning when the query selects other tickets than the words asked for; information when it selects the
        same ones by another name, or leaves out nothing that exists."""
        return NoticeSeverity.INFO if self.kind in self.INFORMING_KINDS else NoticeSeverity.WARNING

    def sentence(self, t: Annotated[LocaleHandler, "Translations in the run's language"]) -> str:
        """About the query, so it fits an answer and a refusal alike."""
        key = f"note_{self.kind}"
        if self.kind == "issue_type_read" and not self.used:
            key = f"{key}_chosen"
        elif self.kind == "issue_type_read" and not self.others:
            key = f"{key}_alone"
        return t(
            f"{_KEY}.{key}",
            field=self.field,
            value=self._value,
            values=", ".join(self.values),
            used=", ".join(self.used),
            keys=", ".join(self.used),
            words=self._value,
            others=", ".join(self.others),
            how=self.how,
        )

    def fact(self) -> str:
        """In English, like the rest of the answer framing."""
        field, value, used, values = self.field, self._value, ", ".join(self.used), ", ".join(self.values)
        match self.kind:
            case "clause_dropped":
                return f"the query was not filtered by the {field} '{value}'; do not say it was"
            case "value_is_project":
                return f"the query read '{value}' as project {used}, not as a {field}, so it did not filter by {field}"
            case "field_missing":
                return f"Jira does not know the field '{field}'; the query ran without it"
            case "exclusion_dropped":
                return f"Jira knows no {field} '{value}'; there was nothing to leave out"
            case "narrowed":
                return f"the query kept only {used}; it does not cover {values}"
            case "value_replaced":
                return f"the query selected by {used}, not by '{value}'"
            case "value_moved":
                return f"the query looked for '{value}' with a {self.how} search"
            case "project_word":
                return f"the query read '{value}' as project {used}"
            case _:
                return f"the query chose the issue types {values}, which the request does not name"

    @property
    def _value(self) -> str:
        return self.values[0] if self.values else ""

    @staticmethod
    def _first_of_each(rejections: Sequence[JiraRejectedValue]) -> list[JiraRejectedValue]:
        """The first record of each field and value; a field Jira did not know only for values it knew."""
        first: dict[tuple[str, str], JiraRejectedValue] = {}
        for rejection in rejections:
            first.setdefault((rejection.field.casefold(), rejection.value.casefold()), rejection)
        rejected = {value for (_, value), rejection in first.items() if not rejection.missing_field}
        return [
            rejection for (_, value), rejection in first.items() if not rejection.missing_field or value not in rejected
        ]

    @classmethod
    def _for_rejection(
        cls, rejection: JiraRejectedValue, condition: str, projects: Sequence[JiraProject]
    ) -> Self | None:
        """The first reading that applies, in this order, or None when the query still selects by the value. A value
        that is a word of a permitted project's name was read as that project, whatever the field, when the query
        reads no other project."""
        field, value = rejection.field, rejection.value
        if rejection.missing_field:
            held = JiraUnknownValue.clause_holding(value, condition) is not None
            return None if held else cls(kind="field_missing", field=field, values=[])
        now = JiraUnknownValue.field_values(condition, field, rejection.negated)
        folded = {written.casefold() for written in now}
        if value.casefold() in folded:
            return None
        keys = cls._project_read(value, condition, projects)
        if keys:
            return cls(kind="value_is_project", field=field, values=[value], used=keys)
        if rejection.negated:
            return cls(kind="exclusion_dropped", field=field, values=[value])
        if folded - {written.casefold() for written in rejection.clause_values}:
            return cls(kind="value_replaced", field=field, values=[value], used=now)
        if now:
            return cls(kind="narrowed", field=field, values=[value], used=now)
        how = JiraUnknownValue.clause_holding(value, condition)
        if how is not None:
            return cls(kind="value_moved", field=field, values=[value], how=how)
        return cls(kind="clause_dropped", field=field, values=[value])

    @staticmethod
    def _project_read(value: str, condition: str, projects: Sequence[JiraProject]) -> list[str]:
        """The projects a word of their name means, when the query reads exactly those. Otherwise "read as project
        GHC" is false: the query read MIL and PYD too, or "import" means GHC, MIL and PYD while the query read MIL
        alone, and the value is a dropped clause like any other."""
        if not JiraUnknownValue.is_project_word(value, projects):
            return []
        keys = JiraUnknownValue.project_keys(value, projects)
        return keys if JiraUnknownValue.read_keys(condition, projects) == set(keys) else []
