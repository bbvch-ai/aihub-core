from datetime import date
from typing import Annotated, Any, Self

from pydantic import BaseModel, Field


class JiraVersion(BaseModel):
    """One fix version of a project as Jira lists it, e.g. for an agent to recognise the release a chat message names.

    Versions belong to a project: two projects can each have a "2.4.0", which are two versions with two ids.
    """

    id: Annotated[str, Field(description="Jira's version id; a search by id needs no quoting and cannot be ambiguous.")]
    name: Annotated[str, Field(description="The version's name, e.g. 2.4.0 or 2026-Q3.")]
    project: Annotated[str, Field(description="Key of the project the version belongs to.")]
    released: Annotated[bool, Field(description="Whether the version is marked released.")] = False
    archived: Annotated[bool, Field(description="Whether the version is archived.")] = False
    start_date: Annotated[date | None, Field(description="When work on the version starts, if set.")] = None
    release_date: Annotated[date | None, Field(description="The planned or actual release date, if set.")] = None
    description: Annotated[str, Field(description="What Jira says of the version; empty when nothing.")] = ""

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any], "One entry of GET /rest/api/2/project/{key}/versions"],
        project: Annotated[str, "Key of the project the versions were listed for"],
    ) -> Self:
        return cls(
            id=str(answer["id"]),
            name=answer["name"],
            project=project,
            released=bool(answer.get("released")),
            archived=bool(answer.get("archived")),
            start_date=cls._day(answer.get("startDate")),
            release_date=cls._day(answer.get("releaseDate")),
            description=answer.get("description") or "",
        )

    def is_overdue(self, today: Annotated[date, "The day in the account's time zone"]) -> bool:
        """Worked out here, because Jira gives its own flag only for some versions."""
        planned = not self.released and not self.archived
        return planned and self.release_date is not None and self.release_date < today

    @staticmethod
    def _day(value: str | None) -> date | None:
        """Only the day is read: Data Center may send a time with it."""
        return date.fromisoformat(value[:10]) if value else None
