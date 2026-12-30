import re
from enum import StrEnum
from typing import Annotated, Self

from swiss_ai_hub.core.jira import JiraTicketField

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError

_SEPARATORS = re.compile(r"[\s\-/]+")


class JiraTermPlace(StrEnum):
    """Where words are looked for: in texts that are loaded and matched in code, or by Jira in the comments."""

    TITLE = "title"
    DESCRIPTION = "description"
    TITLE_OR_DESCRIPTION = "title_or_description"
    COMMENTS = "comments"

    @classmethod
    def named(cls, asked: Annotated[str | None, "The argument terms_in"]) -> Self:
        plain = _SEPARATORS.sub("_", (asked or cls.TITLE_OR_DESCRIPTION).strip().lower())
        place = {"summary": cls.TITLE, "comment": cls.COMMENTS, "text": cls.TITLE_OR_DESCRIPTION}.get(plain, plain)
        if place not in cls:
            raise JiraCallRefusedError(f"terms_in cannot be {plain}. It can be: {', '.join(cls)}. Nothing was read.")
        return cls(place)

    @property
    def ticket_fields(self) -> list[JiraTicketField]:
        """What Jira has to load; nothing for comments."""
        match self:
            case JiraTermPlace.TITLE:
                return [JiraTicketField.SUMMARY]
            case JiraTermPlace.DESCRIPTION:
                return [JiraTicketField.DESCRIPTION]
            case JiraTermPlace.TITLE_OR_DESCRIPTION:
                return [JiraTicketField.SUMMARY, JiraTicketField.DESCRIPTION]
            case JiraTermPlace.COMMENTS:
                return []

    @property
    def words(self) -> str:
        return self.value.replace("_", " ")
