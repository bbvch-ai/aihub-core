import re
from collections.abc import Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_change_filter import JiraChangeFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_term_match import JiraTermMatch
from swiss_ai_hub.agent.agents.jira_agent.jira_term_place import JiraTermPlace

_ORDER_BY = re.compile(r"\border\s+by\b[^\"']*$", re.IGNORECASE)


class JiraSelectionArguments(BaseModel):
    """Which tickets a call is about, the same for a list and a count."""

    model_config = ConfigDict(frozen=True)

    request: Annotated[str, Field(description="In plain words, empty when something else selects.")] = ""
    typed_jql: Annotated[str, Field(description="JQL the user typed, without ORDER BY: a call sorts by itself.")] = ""
    terms: Annotated[list[str], Field(description="Words to look for.")] = []
    place: Annotated[JiraTermPlace, Field(description="Where.")] = JiraTermPlace.TITLE_OR_DESCRIPTION
    assignee: Annotated[str | None, Field(description="A name or a part of it.")] = None
    reporter: Annotated[str | None, Field(description="A name or a part of it.")] = None
    change: Annotated[JiraChangeFilter | None, Field(description="A past change every ticket must have.")] = None

    @classmethod
    def of(
        cls,
        *,
        request: str | None,
        typed_jql: str | None,
        terms: Sequence[str] | str | None,
        terms_in: str | None,
        assignee: str | None,
        reporter: str | None,
        changed_by: str | None,
        change: str | Sequence[str] | None,
        change_since: str | None,
        change_until: str | None,
        grouped_by_person: Annotated[bool, "Whether numbers are asked per person who made the change"] = False,
    ) -> Self:
        """As the model gave them."""
        return cls(
            request=(request or "").strip(),
            typed_jql=_ORDER_BY.sub("", typed_jql or "").strip(),
            terms=JiraTermMatch.terms(terms),
            place=JiraTermPlace.named(terms_in),
            assignee=cls._name(assignee),
            reporter=cls._name(reporter),
            change=JiraChangeFilter.from_arguments(change, changed_by, change_since, change_until, grouped_by_person),
        )

    @property
    def people(self) -> list[str]:
        named = (self.assignee, self.reporter, self.change.person if self.change else None)
        return [name for name in named if name]

    @property
    def narrows(self) -> bool:
        """Whether something beside the request selects tickets, so the request may be missing."""
        return bool(self.typed_jql or self.terms or self.people or self.change)

    @property
    def in_comments(self) -> bool:
        return bool(self.terms) and self.place is JiraTermPlace.COMMENTS

    @staticmethod
    def _name(asked: str | None) -> str | None:
        return (asked or "").strip().strip("'\"").strip() or None
