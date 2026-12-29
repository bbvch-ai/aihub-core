from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_custom_field_kind import JiraCustomFieldKind
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_person import JiraPerson
from swiss_ai_hub.core.jira.jira_sprint import JiraSprint
from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp

JiraCustomFieldValue = Decimal | datetime | date | list[JiraSprint] | list[JiraPerson] | list[str] | str | None

_KIND_OF_TYPE = {
    "com.pyxis.greenhopper.jira:gh-sprint": JiraCustomFieldKind.SPRINT,
    "com.pyxis.greenhopper.jira:gh-epic-link": JiraCustomFieldKind.TEXT,
}
_KIND_OF_VALUES = {
    ("number", None): JiraCustomFieldKind.NUMBER,
    ("string", None): JiraCustomFieldKind.TEXT,
    ("option", None): JiraCustomFieldKind.OPTION,
    ("option-with-child", None): JiraCustomFieldKind.OPTION,
    ("array", "option"): JiraCustomFieldKind.OPTION,
    ("array", "string"): JiraCustomFieldKind.OPTION,
    ("date", None): JiraCustomFieldKind.DATE,
    ("datetime", None): JiraCustomFieldKind.DATE,
    ("user", None): JiraCustomFieldKind.PERSON,
    ("array", "user"): JiraCustomFieldKind.PERSON,
}


class JiraCustomField(BaseModel):
    """A field an administrator or an app added to Jira, such as sprint or story points, and how to read its values.

    Jira shows `name` in the language of the account, but a query takes only the stored name or the id, and a name can
    exist twice. So compare a name with `is_called`, and always write `jql` into a query, never a name.
    """

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="E.g. customfield_10046.")]
    name: Annotated[str, Field(description="As Jira shows it to the account, perhaps translated.")]
    stored_name: Annotated[str, Field(description="As it was created, in whatever language the account reads Jira.")]
    names: Annotated[list[str], Field(description="Every name Jira gives it, those a query takes included.")]
    type: Annotated[
        str | None, Field(description="What made it, e.g. com.pyxis.greenhopper.jira:gh-sprint; the same in any Jira.")
    ] = None
    kind: Annotated[
        JiraCustomFieldKind | None, Field(description="None for a field whose values cannot be read, e.g. an app's.")
    ] = None
    searchable: Annotated[bool, Field(description="Whether a query can use it at all.")] = True
    project: Annotated[
        str | None, Field(description="Key of the one project it belongs to; None if shared. Only Cloud says so.")
    ] = None

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any], "One custom field of GET /rest/api/2/field"],
        project: Annotated[str | None, "Key of the project it belongs to, if it belongs to one"] = None,
    ) -> Self:
        schema = answer.get("schema") or {}
        clause_names = answer.get("clauseNames") or []
        plain = sorted((name for name in clause_names if not name.startswith("cf[")), key=len)
        stored_name = answer.get("untranslatedName") or next(iter(plain), answer["name"])
        return cls(
            id=answer["id"],
            name=answer["name"],
            stored_name=stored_name,
            names=list(dict.fromkeys([answer["name"], stored_name, *plain])),
            type=schema.get("custom"),
            kind=cls._kind_of(schema),
            searchable=bool(clause_names),
            project=project,
        )

    @property
    def jql(self) -> str:
        """``cf[10046]``, which means this field alone, in every language."""
        return f"cf[{self.id.removeprefix('customfield_')}]"

    def is_called(self, name: Annotated[str, "A name, customfield_10046 or cf[10046], as a person writes it"]) -> bool:
        """Ignoring case; whether another field has the same name is for the caller to check."""
        wanted = name.strip().casefold()
        return wanted in {known.casefold() for known in (*self.names, self.id, self.jql)}

    def read(
        self,
        value: Annotated[Any, "The field's value in a search answer; None when it is empty"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
    ) -> JiraCustomFieldValue:
        """What the kind says. A value of another form fails the read: taken for an empty one, it would be missing
        from a sum unnoticed."""
        if self.kind is None:
            raise ValueError(f"The values of {self.id} cannot be read; check its kind first.")
        try:
            return self._read(self.kind, value, zone)
        except (ArithmeticError, AttributeError, KeyError, TypeError, ValueError) as unreadable:
            raise JiraMalformedAnswerError(
                f"Jira returned a value of the field {self.name} ({self.id}) that cannot be read as {self.kind.value}."
            ) from unreadable

    @staticmethod
    def _kind_of(schema: dict[str, Any]) -> JiraCustomFieldKind | None:
        """By the form of the values, so that a field of an app works too if it holds a plain number or text. A sprint
        is known by its type alone, and an epic link holds a key, though Jira says it could be anything."""
        by_values = _KIND_OF_VALUES.get((schema.get("type"), schema.get("items")))
        return _KIND_OF_TYPE.get(schema.get("custom"), by_values)

    @classmethod
    def _read(cls, kind: JiraCustomFieldKind, value: Any, zone: ZoneInfo) -> JiraCustomFieldValue:
        match kind:
            case JiraCustomFieldKind.NUMBER:
                return cls._number(value)
            case JiraCustomFieldKind.TEXT:
                return cls._text(value) if value else None
            case JiraCustomFieldKind.DATE:
                return cls._date(value, zone) if value else None
            case JiraCustomFieldKind.OPTION:
                return [cls._option(entry) for entry in cls._listed(value)]
            case JiraCustomFieldKind.PERSON:
                people = [JiraPerson.from_answer(entry) for entry in cls._listed(value)]
                return [person for person in people if person]
            case JiraCustomFieldKind.SPRINT:
                return [JiraSprint.from_answer(entry, zone) for entry in cls._listed(value)]

    @staticmethod
    def _listed(value: Any) -> list[Any]:
        if value is None:
            return []
        return value if isinstance(value, list) else [value]

    @staticmethod
    def _number(value: float | None) -> Decimal | None:
        """The digits Jira wrote, since 0.1 + 0.2 as floating point is not 0.3; 3.0 becomes 3."""
        if value is None:
            return None
        number = Decimal(str(value))
        return Decimal(int(number)) if number == number.to_integral_value() else number

    @staticmethod
    def _text(value: Any) -> str:
        if not isinstance(value, str):
            raise TypeError(type(value).__name__)
        return value

    @staticmethod
    def _date(value: str, zone: ZoneInfo) -> date | datetime:
        return JiraTimestamp.in_zone(value, zone) if "T" in value else date.fromisoformat(value)

    @classmethod
    def _option(cls, value: dict[str, Any] | str) -> str:
        """A label is a text; an option of two levels holds the second one inside the first."""
        if isinstance(value, str):
            return value
        chosen, child = cls._text(value["value"]), value.get("child")
        return f"{chosen} / {cls._option(child)}" if child else chosen
