from collections.abc import Collection
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_status import JiraStatus
from swiss_ai_hub.core.jira.jira_ticket import JiraTicket


class JiraRelatedTicket(BaseModel):
    """Another ticket as Jira embeds it in the one that was read. Nothing more of it was asked for, so one outside
    the permitted projects is known by its title, status and type alone."""

    model_config = ConfigDict(frozen=True)

    relation: Annotated[str, Field(description="How it relates, e.g. parent, sub-task or Jira's words: is blocked by.")]
    key: Annotated[str, Field(description="Issue key of the other ticket.")]
    summary: Annotated[str, Field(description="Its summary.")] = ""
    issue_type: Annotated[str | None, Field(description="Its issue type name.")] = None
    level: Annotated[
        int | None,
        Field(
            description="Level of its type: -1 sub-task, 0 story or task, 1 epic, above that Jira's own; None on DC."
        ),
    ] = None
    status: Annotated[JiraStatus | None, Field(description="Its status.")] = None
    in_permitted_project: Annotated[
        bool, Field(description="False when it belongs to a project this read may not open tickets of.")
    ]

    @classmethod
    def from_answer(
        cls,
        relation: Annotated[str, "How the ticket relates to the one that was read"],
        answer: Annotated[dict[str, Any], "The ticket as embedded, or as a search returns it"],
        permitted_projects: Annotated[Collection[str], "Keys of the projects tickets may be read from"],
    ) -> Self:
        fields = answer.get("fields") or {}
        issue_type = fields.get("issuetype") or {}
        return cls(
            relation=relation,
            key=answer["key"],
            summary=fields.get("summary") or "",
            issue_type=issue_type.get("name"),
            level=issue_type.get("hierarchyLevel"),
            status=JiraStatus.from_answer(fields["status"]) if fields.get("status") else None,
            in_permitted_project=JiraTicket.project_of(answer["key"]) in permitted_projects,
        )

    @classmethod
    def all_of(
        cls,
        fields: Annotated[dict[str, Any], "The fields of the ticket that was read"],
        permitted_projects: Annotated[Collection[str], "Keys of the projects tickets may be read from"],
    ) -> list[Self]:
        """Its parent, its sub-tasks, then its links in Jira's order."""
        related = [("parent", fields["parent"])] if fields.get("parent") else []
        related += [("sub-task", subtask) for subtask in fields.get("subtasks") or []]
        related += [cls._link(link) for link in fields.get("issuelinks") or []]
        return [cls.from_answer(relation, answer, permitted_projects) for relation, answer in related]

    @staticmethod
    def _link(link: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        side = "outward" if "outwardIssue" in link else "inward"
        return link["type"][side], link[f"{side}Issue"]
