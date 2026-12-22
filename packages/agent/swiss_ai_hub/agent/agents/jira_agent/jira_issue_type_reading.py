import re
from collections.abc import Sequence
from typing import Annotated, ClassVar

from swiss_ai_hub.core.jira import JiraProject

from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_unknown_value import JiraUnknownValue

_WORD = re.compile(r"[a-z0-9à-ÿœ]+")
_ENDINGS = ("s", "es", "n", "en", "x")


class JiraIssueTypeReading:
    """The issue types a condition selects that the request does not name, e.g. Story and Epic written for "features
    and enhancements": Jira accepts them, so no correction ever shows that the model chose them, and the answer
    presented six stories as the features of a release without saying so.

    A type counts as named when the request writes its words, in the singular or a plural, or the German, French or
    Italian name of one of Jira's default types. "Defect", "feature" and "enhancement" name none of them. Earlier
    requests count only when the current one names no listed type, so "compare with 0.326" after "only the bugs"
    keeps Bug named, while "only the stories" after it does not.
    """

    TRANSLATIONS: ClassVar[dict[str, tuple[str, ...]]] = {
        "bug": ("Fehler", "bogue"),
        "task": ("Aufgabe", "tâche", "attività"),
        "subtask": ("Unteraufgabe", "sous-tâche", "sottoattività"),
        "story": ("Geschichte",),
        "epic": ("Epos", "épopée", "epica"),
        "improvement": ("Verbesserung", "amélioration", "miglioramento"),
        "newfeature": ("neue Funktion", "nouvelle fonctionnalité", "nuova funzionalità"),
    }

    @classmethod
    def unnamed(
        cls,
        condition: Annotated[str, "The condition Jira accepted"],
        request: Annotated[str, "The user's message"],
        earlier: Annotated[Sequence[str], "The user's earlier requests, newest first"],
        projects: Annotated[Sequence[JiraProject], "The permitted projects"],
        covered: Annotated[Sequence[str], "Types another note already names"],
    ) -> JiraQueryNote | None:
        """None when the condition selects no type, by id or function only, or only types the request names. Which
        types it selected alone, and which it left out, is said only when every type clause is joined to the rest by
        AND: under an OR the query selects other types too, and the note then names the chosen types only."""
        written = list(
            dict.fromkeys(
                value
                for value in JiraUnknownValue.field_values(condition, "issuetype", negated=False)
                if not value.isdigit()
            )
        )
        listed = list(dict.fromkeys(issue_type for project in projects for issue_type in project.issue_types))
        texts = [request] if any(cls.named(request, issue_type) for issue_type in listed) else [request, *earlier]
        skipped = {issue_type.casefold() for issue_type in covered}
        unnamed = [
            issue_type
            for issue_type in written
            if issue_type.casefold() not in skipped and not any(cls.named(text, issue_type) for text in texts)
        ]
        if not unnamed:
            return None
        if not JiraUnknownValue.joined_by_and(condition, "issuetype"):
            return JiraQueryNote(kind="issue_type_read", field="issuetype", values=unnamed)
        selected = {issue_type.casefold() for issue_type in written}
        others = [
            issue_type
            for issue_type in listed
            if issue_type.casefold() not in selected and cls._joined(issue_type) not in ("subtask", "subtasks")
        ]
        return JiraQueryNote(kind="issue_type_read", field="issuetype", values=unnamed, used=written, others=others)

    @classmethod
    def named(
        cls,
        text: Annotated[str, "What the user wrote"],
        issue_type: Annotated[str, "An issue type's name"],
    ) -> bool:
        """A name without a letter the words are read in is named when the text holds it as written."""
        if not cls._joined(issue_type):
            return issue_type.casefold() in text.casefold()
        words = _WORD.findall(text.casefold())
        names = (issue_type, *cls.TRANSLATIONS.get(cls._joined(issue_type), ()))
        return any(cls._spelled(words, _WORD.findall(name.casefold())) for name in names)

    @classmethod
    def _spelled(cls, words: list[str], tokens: list[str]) -> bool:
        """The name's words in order, or all of them written as one ("subtasks" for Sub-task)."""
        joined = "".join(tokens)
        if any(cls._matches(word, joined) for word in words):
            return True
        return any(
            all(cls._matches(words[start + index], token) for index, token in enumerate(tokens))
            for start in range(len(words) - len(tokens) + 1)
        )

    @staticmethod
    def _matches(word: str, token: str) -> bool:
        return (
            word == token
            or any(word == token + ending for ending in _ENDINGS)
            or (token.endswith("y") and word == f"{token[:-1]}ies")
        )

    @staticmethod
    def _joined(issue_type: str) -> str:
        return "".join(_WORD.findall(issue_type.casefold()))
