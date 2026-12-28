import re
from collections.abc import Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.jira import JiraProject, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_project_clause import JiraProjectClause
from swiss_ai_hub.agent.agents.jira_agent.jira_rejected_value import JiraRejectedValue

_DOES_NOT_EXIST = re.compile(
    r"The value '(?P<value>[^']*)' does not exist for the field '(?P<field>[^']+)'", re.IGNORECASE
)
_FIELD_MISSING = re.compile(r"Field '(?P<field>[^']+)' does not exist", re.IGNORECASE)
_VERSION_FIELDS = {"fixversion", "fixversions", "fix version", "affectedversion", "affectsversion", "affects version"}
_SCOPE_FIELDS = {*_VERSION_FIELDS, "project", "key", "issuekey", "issue", "id"}
_ISSUE_TYPE_FIELDS = {"issuetype", "type"}
_TEXT_FIELDS = {"text", "summary", "description"}
_MOVED_LENGTH = 40
_DOUBLE = r'"(?:[^"\\]|\\.)*+"'
_SINGLE = r"'(?:[^'\\]|\\.)*+'"
_CALL = rf"(?<![\w.])[\w.]++\s*+\((?:{_DOUBLE}|{_SINGLE}|[^()\"'])*+\)"
_LIST = rf"\((?:{_CALL}|{_DOUBLE}|{_SINGLE}|[^()\"'])*+\)"
_VALUES = rf"(?P<values>{_LIST}|{_DOUBLE}|{_SINGLE}|[\w.-]++(?!\s*\())"
_ITEM = re.compile(rf"(?P<call>{_CALL})|(?P<quoted>{_DOUBLE}|{_SINGLE})|(?P<bare>[^,\s\"'()]++(?:\s++[^,\s\"'()]++)*+)")
_ESCAPED = re.compile(r"\\(.)")
_VERSION_CLAUSE = re.compile(
    r"(?<![\w.])(?:fixVersions?|affectedVersion|affectsVersion|[\"'](?:fix|affects) versions?(?:/s)?[\"'])"
    r"\s*(?P<operator>!=|=|\bnot\s+in\b|\bin\b)\s*" + _VALUES,
    re.IGNORECASE,
)
_NO_VALUE = {"empty", "null"}
_FIX_VERSION_CLAUSE = re.compile(
    r"(?<![\w.])(?:fixVersions?|[\"'](?:fixVersions?|fix versions?)[\"'])\s*(?:=|\bin\b)\s*" + _VALUES, re.IGNORECASE
)
_PROJECT_FIELD = r"(?:\bproject|\"project\"|'project')"
_PROJECT_CLAUSE = re.compile(_PROJECT_FIELD + r"\s*(?:=|\bin\b)\s*" + _VALUES, re.IGNORECASE)
_NEGATED_PROJECT_CLAUSE = re.compile(_PROJECT_FIELD + r"\s*(?:!=|\bnot\s+in\b)\s*" + _VALUES, re.IGNORECASE)
_RESTRICTION = re.compile(r"\s*" + _PROJECT_FIELD + r"\s*(?:=|\bin\b)\s*" + _VALUES + r"\s*", re.IGNORECASE)
_TOP_LEVEL_JOIN = re.compile(r"\b(?P<word>AND|OR)\b|(?P<symbol>&&|\|\|)", re.IGNORECASE)
_JOINS = re.compile(r"\b(?:AND|OR|NOT)\b|[\s()!&|]", re.IGNORECASE)
_NEGATION = re.compile(r"\s*(?:NOT\b|!)", re.IGNORECASE)
_TOKEN = re.compile(r"[a-z0-9]+")
_KEY_CLAUSE = re.compile(
    r"(?<![\w.])(?:issueKey|issue|key|id)\s*(?:!=|=|\bnot\s+in\b|\bin\b)\s*" + _VALUES, re.IGNORECASE
)
_TICKET_KEY = re.compile(r"(?P<project>[A-Z][A-Z0-9_]*)-[1-9][0-9]*", re.IGNORECASE)
_FIELD_OPERATOR = r"\s*(?P<operator>!=|=|\bnot\s+in\b|\bin\b)\s*"
_ANY_CLAUSE = re.compile(
    r"(?<![\w.])(?P<field>[\w.\[\]]++|\"[^\"]*+\"|'[^']*+')\s*(?P<operator>!~|~|!=|=|\bnot\s+in\b|\bin\b)\s*" + _VALUES,
    re.IGNORECASE,
)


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
        return cls._missing(cls._clause_values(_VERSION_CLAUSE, condition), versions)

    @classmethod
    def missing_selected_versions(
        cls,
        condition: Annotated[str, "A JQL condition"],
        versions: Annotated[Sequence[JiraVersion], "Every version of the permitted projects"],
    ) -> list[Self]:
        """The missing versions of clauses that select tickets by them. One a clause excludes is left to Jira: told to
        correct it, the model could only exclude a real version instead, which hides that version's tickets."""
        inside = cls._inside_strings(condition)
        selected = [
            value
            for clause in _VERSION_CLAUSE.finditer(condition)
            if not inside[clause.start()] and not cls._excludes(clause, condition, inside)
            for value in cls._values(clause["values"])
        ]
        return cls._missing(selected, versions)

    @classmethod
    def _missing(cls, values: list[str], versions: Sequence[JiraVersion]) -> list[Self]:
        names = {version.name.casefold() for version in versions}
        ids = {version.id for version in versions}
        return [
            cls(kind="version", value=value)
            for value in values
            if value.casefold() not in _NO_VALUE and value.casefold() not in names and value not in ids
        ]

    @classmethod
    def _excludes(cls, clause: re.Match[str], condition: str, inside: list[bool]) -> bool:
        """`!=` and `not in` exclude, and so do `=` and `in` under a `NOT` or `!`, while `!=` under one includes."""
        negated_operator = clause["operator"].casefold().startswith(("!", "not"))
        return negated_operator != cls._under_negation(condition, clause.start(), inside)

    @classmethod
    def named_versions(cls, condition: Annotated[str, "A JQL condition"]) -> list[str]:
        """The fix versions the condition selects by name or id, in order: only from `=` and `in` clauses with no NOT
        or ! before them, never an affects version or a function's argument."""
        inside = cls._inside_strings(condition)
        return list(
            dict.fromkeys(
                value
                for clause in _FIX_VERSION_CLAUSE.finditer(condition)
                if not inside[clause.start()] and not cls._under_negation(condition, clause.start(), inside)
                for value in cls._values(clause["values"])
                if value.casefold() not in _NO_VALUE
            )
        )

    @classmethod
    def searched_words(cls, condition: Annotated[str, "A JQL condition"]) -> list[str]:
        """The words `~` clauses look for in the tickets' text, in order and without their wildcards; words a clause
        excludes with `!~` or a NOT are left out, since finding none of them is no reason for an empty result."""
        inside = cls._inside_strings(condition)
        words = [
            value.replace('"', "").strip("*? ")
            for clause in _ANY_CLAUSE.finditer(condition)
            if clause["operator"] == "~"
            and cls._field(clause) in _TEXT_FIELDS
            and not inside[clause.start()]
            and not cls._in_negated_group(condition, clause.start(), inside)
            for value in cls._values(clause["values"])
        ]
        first_spellings: dict[str, str] = {}
        for word in filter(None, words):
            first_spellings.setdefault(word.casefold(), word)
        return list(first_spellings.values())

    @classmethod
    def restricts_beyond_text(cls, condition: Annotated[str, "A JQL condition"]) -> bool:
        """Whether anything but words and projects narrows the condition: an empty result may then be due to that, and
        blaming the words alone would mislead. Projects do not count, since the reply names them already."""
        rest = _ANY_CLAUSE.sub(
            lambda clause: "" if cls._field(clause) in {*_TEXT_FIELDS, "project"} else clause[0], condition
        )
        return bool(_JOINS.sub("", rest))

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
    def rejected_values(
        cls,
        problems: Annotated[Sequence[str], "Jira's validation problems, in English"],
        condition: Annotated[str, "The condition Jira rejected"],
    ) -> list[JiraRejectedValue]:
        """Every value Jira says it does not know, and every value of a clause whose field it does not know, outside
        the versions, projects and ticket keys, which end the turn instead. Read from Jira's fixed English
        sentences only: in another language nothing is found, and nothing is said rather than something false."""
        rejected = []
        for problem in problems:
            for found in _DOES_NOT_EXIST.finditer(problem):
                if found["field"].casefold() not in _SCOPE_FIELDS:
                    rejected.append(cls._rejected_value(found["field"], found["value"], condition))
            missing = _FIELD_MISSING.search(problem)
            if missing is None or missing["field"].casefold() in _SCOPE_FIELDS:
                continue
            rejected.extend(
                JiraRejectedValue(
                    field=missing["field"], value=value, negated=negated, clause_values=values, missing_field=True
                )
                for values, negated in cls._field_clauses(condition, missing["field"])
                for value in values
            )
        return rejected

    @classmethod
    def field_values(
        cls,
        condition: Annotated[str, "A JQL condition"],
        field: Annotated[str, "The field as Jira names it; issuetype and type are one field"],
        negated: Annotated[
            bool, "Whether to read the clauses that exclude, by operator or a NOT, or those that select"
        ],
    ) -> list[str]:
        """The values the condition's clauses on the field select, or exclude, the field written quoted or not."""
        return [
            value
            for values, excludes in cls._field_clauses(condition, field)
            if excludes == negated
            for value in values
        ]

    @classmethod
    def joined_by_and(
        cls,
        condition: Annotated[str, "A JQL condition"],
        field: Annotated[str, "The field as Jira names it; issuetype and type are one field"],
    ) -> bool:
        """Whether every clause selecting by the field is a whole part of the condition, joined to the rest by AND at
        the top, so the condition selects nothing those values leave out. Under an OR, as in `(issuetype = Story OR
        summary ~ "feature")`, it also selects other types."""
        parts = cls._top_level_parts(cls._unwrapped(condition))
        if parts is None:
            return False
        pattern = cls._field_pattern(field)
        for part in parts:
            if all(excludes for _, excludes in cls._field_clauses(part, field)):
                continue
            unwrapped = cls._unwrapped(part)
            if _NEGATION.match(unwrapped) or pattern.fullmatch(unwrapped) is None:
                return False
        return True

    @classmethod
    def clause_holding(
        cls,
        value: Annotated[str, "A value Jira rejected"],
        condition: Annotated[str, "A JQL condition"],
    ) -> str | None:
        """The field and operator of the first clause holding the value, quoted alike or as whole words ("API" is
        not in `summary ~ "rapid"`), e.g. `summary ~`; None when none holds it."""
        inside = cls._inside_strings(condition)
        for clause in _ANY_CLAUSE.finditer(condition):
            if not inside[clause.start()] and any(
                cls._holds(written, value) for written in cls._values(clause["values"])
            ):
                how = " ".join(f"{clause['field']} {clause['operator']}".replace("`", "").split())
                return how[:_MOVED_LENGTH]
        return None

    @classmethod
    def _rejected_value(cls, field: str, value: str, condition: str) -> JiraRejectedValue:
        """With the clause that holds the value; a clause the patterns do not read is taken as the value alone."""
        wanted = value.casefold()
        for values, negated in cls._field_clauses(condition, field):
            if wanted in (written.casefold() for written in values):
                return JiraRejectedValue(field=field, value=value, negated=negated, clause_values=values)
        negated = cls.in_negated_clause(value, condition)
        return JiraRejectedValue(field=field, value=value, negated=negated, clause_values=[value])

    @staticmethod
    def _field_pattern(field: str) -> re.Pattern[str]:
        names = _ISSUE_TYPE_FIELDS if field.casefold() in _ISSUE_TYPE_FIELDS else {field.casefold()}
        written = "|".join(
            rf"{re.escape(name)}(?![\w\[])|[\"']{re.escape(name)}[\"']" for name in sorted(names, key=len, reverse=True)
        )
        return re.compile(rf"(?<![\w.])(?:{written}){_FIELD_OPERATOR}{_VALUES}", re.IGNORECASE)

    @classmethod
    def _field_clauses(cls, condition: str, field: str) -> list[tuple[list[str], bool]]:
        """Each clause on the field outside strings: its values, and whether it excludes them, read with any NOT
        or ! before it as `_project_clauses` reads it."""
        inside = cls._inside_strings(condition)
        clauses = []
        for clause in cls._field_pattern(field).finditer(condition):
            if inside[clause.start()]:
                continue
            excludes = clause["operator"] == "!=" or clause["operator"].casefold().startswith("not")
            under = cls._under_negation(condition, clause.start(), inside)
            clauses.append((cls._values(clause["values"]), excludes != under))
        return clauses

    @staticmethod
    def _holds(written: str, value: str) -> bool:
        if written.casefold() == value.casefold():
            return True
        wanted, tokens = _TOKEN.findall(value.casefold()), _TOKEN.findall(written.casefold())
        return bool(wanted) and any(
            tokens[start : start + len(wanted)] == wanted for start in range(len(tokens) - len(wanted) + 1)
        )

    @classmethod
    def outside_projects(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[Self]:
        """Every project a positive project clause asks for that is neither a permitted project's key or name nor a
        word of one's name, and every project of a ticket key that is not permitted, upper-cased as Jira writes it.
        Jira accepts a project the account sees, and the scope would then answer with no tickets, as if the project
        had none. A negated clause is left to Jira: excluding a project selects nothing more."""
        named = [
            *(
                value
                for value in cls._project_values(condition, negated=False)
                if not cls.project_keys(value, projects)
            ),
            *(found["project"].upper() for found in cls._ticket_keys(condition)),
        ]
        permitted = {project.key for project in projects}
        return [cls(kind="project", value=value) for value in dict.fromkeys(named) if value not in permitted]

    @classmethod
    def project_keys(
        cls,
        value: Annotated[str, "A project value, as a condition or Jira writes it"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[str]:
        """The permitted projects a value means: the one whose key or full name it is, else every one whose key and
        name hold its words in order ("aihub-core" for GHC "GitHub aihub-core (import)"), else none. The one reading
        of a project value for the condition and for Jira's own sentence alike."""
        wanted = value.strip().casefold()
        exact = [project.key for project in projects if wanted in (project.key.casefold(), project.name.casefold())]
        if exact:
            return exact
        return [project.key for project in projects if cls._words_in_order(value, f"{project.key} {project.name}")]

    @classmethod
    def is_project_word(
        cls,
        value: Annotated[str, "A project value"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> bool:
        """A word of a permitted project's name, as opposed to its key or its full name, which Jira knows itself."""
        wanted = value.strip().casefold()
        exact = any(wanted in (project.key.casefold(), project.name.casefold()) for project in projects)
        return not exact and bool(cls.project_keys(value, projects))

    @classmethod
    def word_clauses(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[JiraProjectClause]:
        """Every project clause, positive or negated, with a value that is a word of a permitted project's name, with
        the keys it means: those of all its words together and the permitted keys it names itself, so a clause
        naming "aihub-core" and "Milvus" is corrected once to both."""
        clauses = []
        for clause, negated, under_negation in cls._project_clauses(condition):
            values = cls._values(clause["values"])
            words = [value for value in values if cls.is_project_word(value, projects)]
            if words:
                keys = [key for value in values for key in cls.project_keys(value, projects)]
                order = [project.key for project in projects if project.key in keys]
                clauses.append(
                    JiraProjectClause(
                        written=clause[0], negated=negated, under_negation=under_negation, words=words, keys=order
                    )
                )
        return clauses

    @classmethod
    def excluded_keys(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> set[str]:
        """The permitted projects the condition excludes, by key, full name or a word of the name, read with any NOT
        or ! before a clause: `NOT project != GHC` includes GHC."""
        return {
            key for value in cls._project_values(condition, negated=True) for key in cls.project_keys(value, projects)
        }

    @staticmethod
    def in_negated_clause(
        value: Annotated[str, "A project value Jira named"],
        condition: Annotated[str, "A JQL condition"],
    ) -> bool:
        """Whether the value follows a negated operator (!=, not in) rather than a positive one. Read loosely, since
        Jira names values in clauses the agent's own patterns do not recognise, e.g. `"project" != "aihub-core"`."""
        operator = re.compile(
            rf"(?P<operator>!=|=|\bnot\s+in\b|\bin\b)\s*\(?[^()=]{{0,200}}?[\"']?{re.escape(value)}[\"']?",
            re.IGNORECASE,
        )
        found = operator.search(condition)
        return found is not None and found["operator"].casefold() not in ("=", "in")

    @classmethod
    def named_in_request(
        cls,
        request: Annotated[str, "The user's message"],
        condition: Annotated[str, "The JQL condition written for it"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> set[str]:
        """The permitted projects a request asks about: each key it writes as a whole word, case-sensitive and not as
        the prefix of a ticket key (a ticket already scopes itself), less those the condition excludes, plus those a
        positive clause of the condition names by a word of their name, unless the word means every one of them
        ("github"), which names none in particular."""
        written = {
            project.key
            for project in projects
            if re.search(rf"(?<![\w-]){re.escape(project.key)}(?!-\d)(?!\w)", request)
        }
        excluded = cls.excluded_keys(condition, projects)
        worded = {
            key
            for value in cls._project_values(condition, negated=False)
            if cls.is_project_word(value, projects) and len(cls.project_keys(value, projects)) < len(projects)
            for key in cls.project_keys(value, projects)
        }
        return (written - excluded) | worded

    @classmethod
    def named_projects(
        cls,
        request: Annotated[str, "The user's message"],
        condition: Annotated[str, "The JQL condition written for it"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> list[JiraProject]:
        """Those the request or its condition is about; all of them when neither names one."""
        chosen = cls.named_in_request(request, condition, projects) | {
            key for value in cls._project_values(condition, negated=False) for key in cls.project_keys(value, projects)
        }
        return [project for project in projects if project.key in chosen] or list(projects)

    @classmethod
    def restricts_to(
        cls,
        condition: Annotated[str, "A JQL condition"],
        keys: Annotated[set[str], "The permitted projects the request names"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> bool:
        """Whether the condition restricts to some of the keys and nothing else (`restricted_keys`): only then is the
        selection no wider than the projects the request names."""
        restricted = cls.restricted_keys(condition, projects)
        return restricted is not None and restricted <= keys

    @classmethod
    def restricted_keys(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> set[str] | None:
        """The keys of the condition's one positive project clause joined by AND to the rest, each a permitted key or
        name, with no OR at the top and no other project clause anywhere; None when it has no such clause."""
        parts = cls._top_level_parts(cls._unwrapped(condition))
        if parts is None:
            return None
        restrictions = [index for index, part in enumerate(parts) if cls._is_restriction(part)]
        if len(restrictions) != 1:
            return None
        values = cls._values(_RESTRICTION.fullmatch(cls._unwrapped(parts[restrictions[0]]))["values"])
        named = [cls._exact_key(value, projects) for value in values]
        if not named or None in named:
            return None
        rest = " AND ".join(part for index, part in enumerate(parts) if index != restrictions[0])
        if cls._clause_values(_PROJECT_CLAUSE, rest) or cls._clause_values(_NEGATED_PROJECT_CLAUSE, rest):
            return None
        return {key for key in named if key is not None}

    @classmethod
    def read_keys(
        cls,
        condition: Annotated[str, "A JQL condition"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
    ) -> set[str] | None:
        """The permitted projects the condition reads: every one when it has no project clause, the restriction's
        keys when it has one, None when its project clauses are anything else."""
        if not cls._project_clauses(condition):
            return {project.key for project in projects}
        return cls.restricted_keys(condition, projects)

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
        versions: Annotated[Sequence[str], "The names of the permitted projects' versions"] = (),
    ) -> Self | None:
        """The first the user named: one the model added may be corrected, but a correction prompted by it could
        also drop or swap one the user named next to it."""
        return next((value for value in unknown if value.named_in(asked, versions)), None)

    def named_in(
        self,
        texts: Annotated[Sequence[str], "What the user wrote"],
        versions: Annotated[Sequence[str], "The names of the permitted projects' versions"] = (),
    ) -> bool:
        """A ticket key counts only whole: GHC-26 is not named by a message about GHC-264. A version does not count
        where it lies only inside a longer version of the permitted projects written whole ("1.0" in "1.0.3"): that is
        the model's slip, which a correction may fix. Anywhere else, inside a longer version that does not exist too,
        the user may have meant it, and a correction could swap it. Projects keep the plain substring test: a
        word-boundary rule would miss "Kundenportal" for Portal and drop the clause, reading every project."""
        wanted = self.value.casefold()
        if not wanted:
            return False
        if self.kind == "ticket":
            whole = re.compile(rf"(?<![\w-]){re.escape(wanted)}(?!\d)", re.IGNORECASE)
            return any(whole.search(text) for text in texts)
        if self.kind == "version":
            texts = self._without_longer_versions(texts, versions)
        return any(wanted in text.casefold() for text in texts)

    def _without_longer_versions(self, texts: Sequence[str], versions: Sequence[str]) -> list[str]:
        """The texts with every existing version that contains this one taken out where it stands alone, with an
        optional `v` before it; "1.0.30", "1.0.3-beta" or "1.0.3~rc1" stay, since the user may mean a version that
        does not exist. Pasted text often carries a Unicode hyphen or an en dash (U+2010 to U+2013) for the hyphen;
        an em dash or Markdown's `*` ends a version in a sentence ("**1.0.3**", "1.0.3—and why?")."""
        wanted = self.value.casefold()
        longer = sorted(
            {name for name in versions if len(name) > len(wanted) and wanted in name.casefold()}, key=len, reverse=True
        )
        if not longer:
            return list(texts)
        alone = re.compile(
            r"(?<![\w.+-])v?(?:" + "|".join(map(re.escape, longer)) + r")(?![\w+~\u2010-\u2013-]|\.\w)", re.IGNORECASE
        )
        return [alone.sub(" ", text) for text in texts]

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
    def _project_clauses(cls, condition: str) -> list[tuple[re.Match[str], bool, bool]]:
        """Every project clause outside strings, whether it excludes, and whether a `NOT` or `!` written right before
        it, with only opening parentheses between (`!(project = X)`), turns its operator around: `!=` and `not in`
        exclude, and so do `=` and `in` under such a negation, while `!=` under one includes."""
        inside = cls._inside_strings(condition)
        clauses = []
        for pattern, operator_negated in ((_PROJECT_CLAUSE, False), (_NEGATED_PROJECT_CLAUSE, True)):
            for clause in pattern.finditer(condition):
                if not inside[clause.start()]:
                    under = cls._under_negation(condition, clause.start(), inside)
                    clauses.append((clause, operator_negated != under, under))
        return clauses

    @classmethod
    def _project_values(cls, condition: str, negated: bool) -> list[str]:
        return [
            value
            for clause, excludes, _ in cls._project_clauses(condition)
            if excludes == negated
            for value in cls._values(clause["values"])
        ]

    @staticmethod
    def _under_negation(condition: str, start: int, inside: list[bool]) -> bool:
        """Read backwards over whitespace and opening parentheses only, so the cost stays linear in the condition."""
        index = start - 1
        while index >= 0 and (condition[index].isspace() or condition[index] == "("):
            index -= 1
        if index < 0 or inside[index]:
            return False
        if condition[index] == "!":
            return True
        word_start = index - 2
        return (
            word_start >= 0
            and condition[word_start : index + 1].upper() == "NOT"
            and (word_start == 0 or not (condition[word_start - 1].isalnum() or condition[word_start - 1] == "_"))
        )

    @classmethod
    def _in_negated_group(cls, condition: str, start: int, inside: list[bool]) -> bool:
        """`_under_negation` for a clause anywhere in a negated group, not only for the first one."""
        groups: list[int] = []
        for index in range(start):
            if inside[index]:
                continue
            if condition[index] == "(":
                groups.append(index)
            elif condition[index] == ")" and groups:
                groups.pop()
        return any(cls._under_negation(condition, position, inside) for position in (start, *groups))

    @staticmethod
    def _field(clause: re.Match[str]) -> str:
        return clause["field"].strip("\"'").casefold()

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

    @staticmethod
    def _words_in_order(value: str, name: str) -> bool:
        wanted = _TOKEN.findall(value.casefold())
        tokens = iter(_TOKEN.findall(name.casefold()))
        return bool(wanted) and all(word in tokens for word in wanted)

    @staticmethod
    def _exact_key(value: str, projects: Sequence[JiraProject]) -> str | None:
        wanted = value.strip().casefold()
        return next(
            (project.key for project in projects if wanted in (project.key.casefold(), project.name.casefold())), None
        )

    @classmethod
    def _is_restriction(cls, part: str) -> bool:
        if _NEGATION.match(part):
            return False
        unwrapped = cls._unwrapped(part)
        return not _NEGATION.match(unwrapped) and _RESTRICTION.fullmatch(unwrapped) is not None

    @classmethod
    def _unwrapped(cls, text: str) -> str:
        """Without the parentheses that enclose all of it, however many pairs, in one pass over the text."""
        closing = cls._closing_parentheses(text)
        start, end = 0, len(text)
        while True:
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            if start >= end or text[start] != "(" or closing.get(start) != end - 1:
                return text[start:end]
            start, end = start + 1, end - 1

    @classmethod
    def _closing_parentheses(cls, text: str) -> dict[int, int]:
        """Where each opening parenthesis outside strings is closed, by the opening one's position."""
        inside, closing, opened = cls._inside_strings(text), {}, []
        for index, character in enumerate(text):
            if inside[index]:
                continue
            if character == "(":
                opened.append(index)
            elif character == ")" and opened:
                closing[opened.pop()] = index
        return closing

    @classmethod
    def _top_level_parts(cls, condition: str) -> list[str] | None:
        """The condition split at its top-level AND and &&, outside strings and parentheses; None when an OR or ||
        joins anything at the top."""
        inside, depths, depth = cls._inside_strings(condition), [], 0
        for index, character in enumerate(condition):
            depths.append(depth)
            if not inside[index] and character in "()":
                depth += 1 if character == "(" else -1
        parts, start = [], 0
        for join in _TOP_LEVEL_JOIN.finditer(condition):
            if inside[join.start()] or depths[join.start()] != 0:
                continue
            if (join["word"] or join["symbol"]).upper() in ("OR", "||"):
                return None
            parts.append(condition[start : join.start()])
            start = join.end()
        return [*parts, condition[start:]]
