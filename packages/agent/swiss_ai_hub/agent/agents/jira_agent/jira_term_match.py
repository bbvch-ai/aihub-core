from collections import Counter
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketField, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_extremes import JiraExtremes
from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText
from swiss_ai_hub.agent.agents.jira_agent.jira_term import JiraTerm
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace

_BETWEEN_TEXTS = "\n|\n"


class JiraTermMatch(BaseModel):
    """Which tickets hold which of the words in their title or description, matched in code. Comments are searched by
    Jira itself, since loading them all would take far too long."""

    COMMENTS_FOUND_NONE: ClassVar[str] = (
        "Total: 0 tickets. Jira's search found none. That is no proof that there are none."
    )
    MOST_WORDS: ClassVar[int] = 8

    model_config = ConfigDict(frozen=True)

    place: Annotated[JiraTermPlace, Field(description="Where the words were looked for.")]
    with_words: Annotated[list[JiraTicketOverview], Field(description="Tickets with at least one of the words.")]
    without_words: Annotated[list[JiraTicketOverview], Field(description="Tickets with none of them.")]
    matched: Annotated[
        dict[str, Counter[str]], Field(description="By term, in how many tickets each word it was found in stands.")
    ]
    tickets_per_term: Annotated[dict[str, int], Field(description="By term, how many tickets have it.")]

    @classmethod
    def terms(cls, asked: Annotated[Sequence[str] | str | None, "The argument terms"]) -> list[str]:
        given = [asked] if isinstance(asked, str) else [str(term) for term in asked or []]
        return list(dict.fromkeys(term.strip() for term in given if term.strip()))

    @classmethod
    def of(
        cls,
        tickets: Annotated[Sequence[JiraTicketOverview], "The tickets, with the fields of the place loaded"],
        terms: Annotated[Sequence[str], "The words or phrases, at least one"],
        place: Annotated[JiraTermPlace, "Where to look, not in comments"],
    ) -> Self:
        """Raises for comments and without a term: both would read as "no ticket has the words"."""
        if place is JiraTermPlace.COMMENTS:
            raise ValueError("Words in comments are searched by Jira, not in the loaded tickets.")
        cls._require(terms)
        texts = [JiraTerm.readable(_BETWEEN_TEXTS.join(cls._texts(ticket, place))) for ticket in tickets]
        searches = {term: JiraTerm(text=term) for term in terms}
        found = {term: [search.matched_in(text) for text in texts] for term, search in searches.items()}
        hit = [any(words[index] for words in found.values()) for index in range(len(texts))]
        return cls(
            place=place,
            with_words=[ticket for ticket, has in zip(tickets, hit, strict=True) if has],
            without_words=[ticket for ticket, has in zip(tickets, hit, strict=True) if not has],
            matched={term: Counter(word for words in per_text for word in words) for term, per_text in found.items()},
            tickets_per_term={term: sum(map(bool, per_text)) for term, per_text in found.items()},
        )

    @classmethod
    def comment_clause(cls, terms: Annotated[Sequence[str], "The words or phrases, at least one"]) -> str:
        """Any of them, as one condition for Jira's own search. Raises without a term: an empty condition would select
        every ticket."""
        cls._require(terms)
        return " OR ".join(JiraTerm(text=term).comment_clause for term in terms)

    @staticmethod
    def comment_note(terms: Annotated[Sequence[str], "The words or phrases, at least one"]) -> str:
        named = " or ".join(f"'{term}'" for term in terms)
        return (
            f"Only tickets with {named} in a comment. Matched by Jira's own search in comments; the number is "
            "approximate."
        )

    @property
    def lines(self) -> list[str]:
        """Both groups in numbers, then each term with the words it was found in."""
        total = len(self.with_words) + len(self.without_words)
        found = JiraNumberText.share(len(self.with_words), total) if total else "0 of 0"
        ranked = sorted(self.tickets_per_term, key=lambda term: -self.tickets_per_term[term])
        lines = [
            f"With at least one of the words in the {self.place.words}: {found}. "
            f"With none of them: {len(self.without_words)}.",
            *(
                f"- {term}: {JiraNumberText.tickets(self.tickets_per_term[term])}{self._words_of(term)}"
                for term in ranked
            ),
        ]
        if len(ranked) > 1:
            lines += [
                *JiraExtremes.lines(self.tickets_per_term),
                "A ticket with several of the words counts under each.",
            ]
        return lines

    def _words_of(self, term: str) -> str:
        words = self.matched[term]
        if not words:
            return ""
        ranked = sorted(words, key=lambda word: (-words[word], word))
        shown = ", ".join(f"{word} {words[word]}" for word in ranked[: self.MOST_WORDS])
        return f" (words matched: {shown}{', and others' if len(words) > self.MOST_WORDS else ''})"

    @staticmethod
    def _require(terms: Sequence[str]) -> None:
        if not terms:
            raise ValueError("There is no word to look for.")

    @staticmethod
    def _texts(ticket: JiraTicketOverview, place: JiraTermPlace) -> list[str]:
        loaded = {
            JiraTicketField.SUMMARY: lambda: ticket.summary,
            JiraTicketField.DESCRIPTION: lambda: ticket.description,
        }
        return [loaded[field]() for field in place.ticket_fields]
