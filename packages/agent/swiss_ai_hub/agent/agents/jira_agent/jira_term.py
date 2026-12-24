import re
import unicodedata
from functools import cached_property
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraJql

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError

_MACRO = re.compile(
    r"(?<!\{)\{(?:code|noformat|color|quote|panel|anchor|toc|excerpt|info|note|tip|warning)(?::[^}\n]*)?\}(?!\})",
    re.IGNORECASE,
)
_ADDRESS = re.compile(r"(?:https?://|www\.|mailto:)[^\s|\]>)\"]*", re.IGNORECASE)
_CAPITAL_INSIDE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_GAP = re.compile(r"[\s\-]+")
_SPACE = re.compile(r"\s+")
_REST_OF_WORD = re.compile(r"\w*")
_SEARCH_CHARACTERS = re.compile(r'([+\-&|!(){}\[\]^~*?\\:"])')
_SHORT = 3


class JiraTerm(BaseModel):
    """One word or phrase to look for in tickets, ignoring case, accents, spaces and hyphens.

    A match begins where a word begins, or at a capital inside one ("QueryNode"). A short term must also end there,
    since "AI" is in "Email". Wiki macros and link addresses are no text of the ticket: every ticket with a link to
    its repository would otherwise be about whatever the address holds.
    """

    model_config = ConfigDict(frozen=True)

    text: Annotated[str, Field(description="The term as it was asked for.")]

    @staticmethod
    def readable(text: Annotated[str, "A title or a raw description"]) -> str:
        """The text the terms are matched in. The case is kept, as a capital can begin a word."""
        bare = _ADDRESS.sub(" ", _MACRO.sub(" ", text))
        decomposed = unicodedata.normalize("NFD", bare)
        return "".join(letter for letter in decomposed if not unicodedata.combining(letter)).replace("ß", "ss")

    @cached_property
    def pattern(self) -> re.Pattern[str]:
        parts = self._parts
        version = r"|(?<=[vV])(?<![^\W_][vV])" if parts[0][0].isdigit() else ""
        body = r"[\s\-]*".join(f"(?i:{re.escape(part)})" for part in parts)
        return re.compile(rf"(?:(?<![^\W_])|(?<=[a-z])(?=[A-Z]){version}){body}{self._end}")

    def matched_in(self, readable: Annotated[str, "What `readable` made of a text"]) -> set[str]:
        """The whole words the term was found in, as written: "restart" for REST."""
        return {
            _SPACE.sub(" ", found[0] + _REST_OF_WORD.match(readable, found.end())[0])
            for found in self.pattern.finditer(readable)
        }

    @property
    def comment_clause(self) -> str:
        """In quotes for the exact word, or with a `*` for its other forms, which the quotes switch off. The start of
        a phrase, a short term or a version would find too much."""
        word, is_short = self.text.strip(), self._is_short
        escaped = _SEARCH_CHARACTERS.sub(r"\\\1", word)
        quoted = f"comment ~ {JiraJql.string_literal(f'"{escaped}"')}"
        if _GAP.search(word) or is_short or word[-1].isdigit():
            return quoted
        return f"{quoted} OR comment ~ {JiraJql.string_literal(f'{escaped}*')}"

    @property
    def _parts(self) -> list[str]:
        parts = [part for part in _GAP.split(_CAPITAL_INSIDE.sub(" ", self.readable(self.text))) if part]
        if not any(letter.isalnum() for part in parts for letter in part):
            raise JiraCallRefusedError(f"'{self.text}' is not a word to look for. Nothing was read.")
        return parts

    @property
    def _is_short(self) -> bool:
        return sum(letter.isalnum() for part in self._parts for letter in part) <= _SHORT

    @property
    def _end(self) -> str:
        if self._is_short:
            return r"s?(?![^\W_])"
        return r"(?!\d)" if self._parts[-1][-1].isdigit() else ""
