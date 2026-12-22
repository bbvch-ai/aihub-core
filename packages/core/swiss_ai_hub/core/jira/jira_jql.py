import re
from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.jira.jira_invalid_query_error import JiraInvalidQueryError
from swiss_ai_hub.core.jira.jira_version import JiraVersion

_ORDER_BY = re.compile(r"\border\s+by\b", re.IGNORECASE)
_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_QUOTES = ('"', "'")


class JiraJql:
    """Builds the JQL a ticket search sends, so that values taken from a chat message stay values."""

    @staticmethod
    def string_literal(value: Annotated[str, "Any text, e.g. a version name read from a chat message"]) -> str:
        """A quoted JQL string: ``2.4" OR project = HR`` stays one value instead of widening the query."""
        return '"' + "".join(_ESCAPES.get(character, character) for character in value) + '"'

    @staticmethod
    def fix_version_clause(versions: Annotated[Sequence[JiraVersion], "The versions whose tickets to find"]) -> str:
        """Matches by id: a version named like a number would otherwise be read as an id, and one name in two
        projects is two versions."""
        if not versions:
            raise ValueError("A fix version clause needs at least one version.")
        return f"fixVersion in ({', '.join(str(int(version.id)) for version in versions)})"

    @classmethod
    def structure_problems(cls, clause: Annotated[str, "One JQL condition, e.g. written by a model"]) -> list[str]:
        """What is wrong with a clause's structure, read outside its quoted strings, before Jira sees it.

        Parentheses are what keeps a clause inside its own condition: ``issuetype = Bug) OR (labels = internal``
        closes the one around it and escapes the project restriction. ``\\`` escapes the next character everywhere,
        so ``"a\\")"`` is one string.
        """
        unquoted, unterminated = cls._outside_strings(clause)
        problems = []
        if unterminated:
            problems.append("a quoted string or an escape is left open")
        depth = 0
        for character in unquoted:
            depth += {"(": 1, ")": -1}.get(character, 0)
            if depth < 0:
                problems.append("a closing parenthesis has no opening one")
                break
        if depth > 0:
            problems.append("an opening parenthesis is never closed")
        if _ORDER_BY.search(unquoted):
            problems.append("a clause must not contain ORDER BY: the search sets the order itself")
        return problems

    @classmethod
    def compose(
        cls,
        project_keys: Annotated[list[str], "Keys of the projects every ticket must belong to"],
        clauses: Annotated[Sequence[str], "JQL conditions every ticket must also match; empty ones are skipped"],
    ) -> str:
        """Each clause is parenthesised, so an ``OR`` in one cannot reach past the project restriction; a clause
        whose structure could, is refused with its index in ``clauses``."""
        for index, clause in enumerate(clauses):
            problems = cls.structure_problems(clause.strip())
            if problems:
                raise JiraInvalidQueryError(problems, clause_index=index)
        projects = ", ".join(cls.string_literal(key) for key in project_keys)
        conditions = [f"project in ({projects})", *(f"({clause.strip()})" for clause in clauses if clause.strip())]
        composed = " AND ".join(conditions)
        problems = cls.structure_problems(composed)
        if problems:
            raise JiraInvalidQueryError(problems)
        return composed

    @staticmethod
    def _outside_strings(clause: str) -> tuple[str, bool]:
        """The clause with every quoted string and escaped character blanked out, and whether a string is left
        open."""
        kept: list[str] = []
        quote: str | None = None
        escaped = False
        for character in clause:
            if escaped:
                escaped = False
                kept.append(" ")
            elif character == "\\":
                escaped = True
                kept.append(" ")
            elif quote is not None:
                quote = None if character == quote else quote
                kept.append(" ")
            elif character in _QUOTES:
                quote = character
                kept.append(" ")
            else:
                kept.append(character)
        return "".join(kept), quote is not None or escaped
