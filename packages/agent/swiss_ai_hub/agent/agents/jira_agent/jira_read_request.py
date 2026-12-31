import re
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketPart

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError

_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")
_SEPARATORS = re.compile(r"[\s\-]+")
_SPELLINGS = {
    "comment": JiraTicketPart.COMMENTS,
    "links": JiraTicketPart.RELATED,
    "linked_tickets": JiraTicketPart.RELATED,
    "subtasks": JiraTicketPart.RELATED,
    "sub_tasks": JiraTicketPart.RELATED,
    "parent": JiraTicketPart.RELATED,
    "changes": JiraTicketPart.HISTORY,
    "changelog": JiraTicketPart.HISTORY,
}


class JiraReadRequest(BaseModel):
    """Which tickets to read, and which parts of them. The latest change alone is short, so it is also shown for
    tickets beyond the first 20."""

    MOST_TICKETS: ClassVar[int] = 20
    MOST_LATEST_CHANGES: ClassVar[int] = 100

    model_config = ConfigDict(frozen=True)

    keys: Annotated[list[str], Field(description="Every key asked for, once, in the order given.")]
    not_keys: Annotated[list[str], Field(description="What is no ticket key.")]
    include: Annotated[list[JiraTicketPart], Field(description="The parts asked for.")]

    @classmethod
    def of(
        cls,
        keys: Annotated[Sequence[str] | str | None, "As the model gave them"],
        include: Annotated[Sequence[str] | str | None, "As the model gave them"],
    ) -> Self:
        given = [keys] if isinstance(keys, str) else [str(key) for key in keys or []]
        asked = list(dict.fromkeys(key.strip().upper() for key in given))
        valid = [key for key in asked if _KEY.fullmatch(key)]
        if not valid:
            raise JiraCallRefusedError(f"Not ticket keys: {', '.join(asked) or '(none)'}. Nothing was read.")
        return cls(keys=valid, not_keys=[key for key in asked if key not in valid], include=cls._parts(include))

    @property
    def read(self) -> list[str]:
        return self.keys[: self.MOST_TICKETS]

    @property
    def latest_only(self) -> list[str]:
        return self.keys[self.MOST_TICKETS : self.MOST_LATEST_CHANGES] if self.with_history else []

    @property
    def beyond(self) -> list[str]:
        """Those of which nothing is read."""
        return self.keys[self.MOST_LATEST_CHANGES if self.with_history else self.MOST_TICKETS :]

    @property
    def with_history(self) -> bool:
        return JiraTicketPart.HISTORY in self.include

    @staticmethod
    def _parts(asked: Sequence[str] | str | None) -> list[JiraTicketPart]:
        names = [asked] if isinstance(asked, str) else [str(name) for name in asked or []]
        plain = [_SEPARATORS.sub("_", name.strip().lower()) for name in names if name.strip()]
        parts = [_SPELLINGS.get(name, name) for name in plain]
        if wrong := [part for part in parts if part not in JiraTicketPart]:
            raise JiraCallRefusedError(
                f"include cannot be {', '.join(wrong)}. It can be: {', '.join(JiraTicketPart)}. Nothing was read."
            )
        return list(dict.fromkeys(JiraTicketPart(part) for part in parts))
