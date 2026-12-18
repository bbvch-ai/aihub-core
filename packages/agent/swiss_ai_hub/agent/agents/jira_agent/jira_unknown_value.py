import re
from collections.abc import Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.jira import JiraVersion

_DOES_NOT_EXIST = re.compile(
    r"The value '(?P<value>[^']*)' does not exist for the field '(?P<field>[^']+)'", re.IGNORECASE
)
_VERSION_FIELDS = {"fixversion", "fixversions", "fix version", "affectedversion", "affectsversion", "affects version"}
_DOUBLE = r'"(?:[^"\\]|\\.)*+"'
_SINGLE = r"'(?:[^'\\]|\\.)*+'"
_CALL = rf"(?<![\w.])[\w.]++\s*+\((?:{_DOUBLE}|{_SINGLE}|[^()\"'])*+\)"
_LIST = rf"\((?:{_CALL}|{_DOUBLE}|{_SINGLE}|[^()\"'])*+\)"
_VALUES = rf"(?P<values>{_LIST}|{_DOUBLE}|{_SINGLE}|[\w.-]++(?!\s*\())"
_ITEM = re.compile(rf"(?P<call>{_CALL})|(?P<quoted>{_DOUBLE}|{_SINGLE})|(?P<bare>[^,\s\"'()]++(?:\s++[^,\s\"'()]++)*+)")
_ESCAPED = re.compile(r"\\(.)")
_VERSION_CLAUSE = re.compile(
    r"(?<![\w.])(?:fixVersions?|affectedVersion|affectsVersion|[\"'](?:fix|affects) versions?(?:/s)?[\"'])"
    r"\s*(?:!=|=|\bnot\s+in\b|\bin\b)\s*" + _VALUES,
    re.IGNORECASE,
)
_NO_VALUE = {"empty", "null"}
_PROJECT_CLAUSE = re.compile(r"\bproject\s*(?:=|\bin\b)\s*" + _VALUES, re.IGNORECASE)
_KEY_CLAUSE = re.compile(
    r"(?<![\w.])(?:issueKey|issue|key|id)\s*(?:!=|=|\bnot\s+in\b|\bin\b)\s*" + _VALUES, re.IGNORECASE
)
_TICKET_KEY = re.compile(r"(?P<project>[A-Z][A-Z0-9_]*)-[1-9][0-9]*", re.IGNORECASE)


class JiraUnknownValue(BaseModel):
    """A version, project or ticket a condition names that the permitted projects do not have.

    When the user named it, correcting the condition could only swap it for another value or drop it, and the answer
    would then be about something the user did not ask for: a ticket key "corrected" from GHC-2646 to 2646 could land
    on an existing ticket. The turn ends with what does exist instead.
    """

    kind: Annotated[Literal["version", "project", "ticket"], Field(description="What the condition names.")]
    value: Annotated[str, Field(description="The value as the condition or Jira wrote it.")]

    @classmethod
    def missing_versions(
        cls,
        condition: Annotated[str, "A JQL condition"],
        versions: Annotated[Sequence[JiraVersion], "Every version of the permitted projects"],
    ) -> list[Self]:
        """Every version the condition names by name or id that the permitted projects do not have, found before Jira
        is asked. Jira's own answer cannot be relied on for it: it words the problem in the account's language, and it
        accepts a version that only a project outside the permitted ones has. Functions such as `releasedVersions()`,
        `EMPTY` and text inside quoted strings are not values."""
        names = {version.name.casefold() for version in versions}
        ids = {version.id for version in versions}
        return [
            cls(kind="version", value=value)
            for value in cls._clause_values(_VERSION_CLAUSE, condition)
            if value.casefold() not in _NO_VALUE and value.casefold() not in names and value not in ids
        ]

    @classmethod
    def in_problems(cls, problems: Annotated[Sequence[str], "Jira's validation problems, in English"]) -> Self | None:
        """Jira names a value missing from a version or project field in one fixed English sentence. A second net
        behind `missing_versions` and `outside_projects`: an account set to another language words it differently, and
        its problem goes back to the model as any other."""
        for problem in problems:
            found = _DOES_NOT_EXIST.search(problem)
            if found is None:
                continue
            field = found["field"].casefold()
            if field in _VERSION_FIELDS:
                return cls(kind="version", value=found["value"])
            if field == "project":
                return cls(kind="project", value=found["value"])
        return None

    @classmethod
    def outside_projects(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[str], "Keys of the permitted projects"],
    ) -> list[Self]:
        """Every project the condition asks for by key, or through the key of one of its tickets, that is not
        permitted. Jira accepts one the account sees, and the scope would then answer with no tickets, as if the
        project had none."""
        permitted = {project.casefold() for project in projects}
        named = [
            *cls._clause_values(_PROJECT_CLAUSE, condition),
            *(found["project"] for found in cls._ticket_keys(condition)),
        ]
        return [cls(kind="project", value=value) for value in dict.fromkeys(named) if value.casefold() not in permitted]

    @classmethod
    def named_tickets(
        cls,
        condition: Annotated[str, "A JQL condition"],
        asked: Annotated[Sequence[str], "What the user wrote"],
    ) -> list[str]:
        """Every ticket key a `key`, `issue`, `issueKey` or `id` clause names that the user wrote too, upper-cased
        for Jira. Whether it exists is Jira's to tell, but by its status only, never by its words."""
        named = [found[0].upper() for found in cls._ticket_keys(condition)]
        return [key for key in dict.fromkeys(named) if cls(kind="ticket", value=key).named_in(asked)]

    @classmethod
    def first_named(
        cls,
        unknown: Annotated[Sequence[Self], "Values a condition names that do not exist"],
        asked: Annotated[Sequence[str], "What the user wrote"],
    ) -> Self | None:
        """The first the user named: one the model added may be corrected, but a correction prompted by it could
        also drop or swap one the user named next to it."""
        return next((value for value in unknown if value.named_in(asked)), None)

    def named_in(self, texts: Annotated[Sequence[str], "What the user wrote"]) -> bool:
        """A ticket key counts only whole: GHC-26 is not named by a message about GHC-264."""
        wanted = self.value.casefold()
        if not wanted:
            return False
        if self.kind == "ticket":
            whole = re.compile(rf"(?<![\w-]){re.escape(wanted)}(?!\d)", re.IGNORECASE)
            return any(whole.search(text) for text in texts)
        return any(wanted in text.casefold() for text in texts)

    @classmethod
    def _ticket_keys(cls, condition: str) -> list[re.Match[str]]:
        """Values that are not keys, such as a numeric id or a function, are left to Jira."""
        return [
            found
            for value in cls._clause_values(_KEY_CLAUSE, condition)
            if (found := _TICKET_KEY.fullmatch(value)) is not None
        ]

    @staticmethod
    def _inside_strings(text: str) -> list[bool]:
        """For each position, whether it lies in a quoted JQL string, where `project = X` is text being searched
        for. One pass for the whole condition, so a condition of many clauses costs linear time."""
        inside, quote, escaped = [], None, False
        for character in text:
            inside.append(quote is not None)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif quote is None and character in "\"'":
                quote = character
            elif character == quote:
                quote = None
        return inside

    @classmethod
    def _clause_values(cls, clause_pattern: re.Pattern[str], condition: str) -> list[str]:
        inside = cls._inside_strings(condition)
        return [
            value
            for clause in clause_pattern.finditer(condition)
            if not inside[clause.start()]
            for value in cls._values(clause["values"])
        ]

    @staticmethod
    def _values(written: str) -> list[str]:
        """The values of one clause: a list's items split on commas outside quotes, each quoted one without exactly
        its delimiting quotes and with its escapes resolved, so a version named `2.0, hotfix` or `2.0 "LTS"` is read
        whole. A function such as `releasedVersions("ALPHA")` is one item and not a value: its argument names no
        version. The patterns take every repetition possessively, so a malformed condition costs linear time."""
        inner = written[1:-1] if written.startswith("(") else written
        values = []
        for item in _ITEM.finditer(inner):
            if item["call"]:
                continue
            quoted = item["quoted"]
            value = _ESCAPED.sub(r"\1", quoted[1:-1]) if quoted else item["bare"]
            if value.strip():
                values.append(value.strip())
        return values
