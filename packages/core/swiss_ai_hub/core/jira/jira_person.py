import unicodedata
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field


class JiraPerson(BaseModel):
    """Someone a ticket or a change names. Only the id and the display name are kept: Jira also sends an e-mail
    address, avatars and a time zone, which no answer needs."""

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="What JQL finds the person by: the account id on Cloud, the username on DC.")]
    name: Annotated[str | None, Field(description="Display name; None when Jira gives none.")] = None

    @classmethod
    def from_answer(cls, answer: Annotated[dict[str, Any] | None, "A person as Jira embeds one"]) -> Self | None:
        """None for nobody, e.g. an unassigned ticket or a change an app made without an author."""
        answer = answer or {}
        person_id = answer.get("accountId") or answer.get("name") or answer.get("key")
        return cls(id=person_id, name=answer.get("displayName") or None) if person_id else None

    def matches(self, name: Annotated[str, "A name or part of one, as a user writes it"]) -> bool:
        """Every word given is a whole word of the display name, in any order, ignoring case and accents: "Jan" is
        not "Jana"."""
        wanted = self._words(name)
        return bool(wanted) and wanted <= self._words(self.name or "")

    @staticmethod
    def _words(text: str) -> set[str]:
        """Punctuation around a word is dropped, so "Meier, Anna" is found by "Anna Meier"; a hyphen inside stays."""
        decomposed = unicodedata.normalize("NFD", text)
        plain = "".join(character for character in decomposed if not unicodedata.combining(character)).casefold()
        return {word for part in plain.split() if (word := JiraPerson._without_edges(part))}

    @staticmethod
    def _without_edges(part: str) -> str:
        edges = {character for character in part if not (character.isalnum() or character == "_")}
        return part.strip("".join(edges))
