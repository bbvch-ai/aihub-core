from typing import Annotated, Any, Self

from pydantic import BaseModel, Field


class JiraProject(BaseModel):
    """One permitted project as Jira describes it, e.g. for an agent to recognise a request that names the product
    rather than the key, or to write an issue type the project knows."""

    key: Annotated[str, Field(description="The project key, e.g. GHC.")]
    name: Annotated[str, Field(description="The project's name in Jira, e.g. GitHub aihub-core (import).")]
    issue_types: Annotated[
        list[str], Field(description="The names of the issue types the project lists; empty when Jira lists none.")
    ] = []
    id: Annotated[str, Field(description="Jira's id of the project, by which a field says whose it is.")] = ""

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any], "The answer of GET /rest/api/2/project/{key}"],
        key: Annotated[str, "The configured key the project was asked for"],
    ) -> Self:
        """A project answer without `issueTypes` lists none, rather than failing a read that needs no type."""
        listed = [issue_type.get("name") for issue_type in answer.get("issueTypes") or []]
        return cls(
            key=key,
            name=answer.get("name") or key,
            id=str(answer.get("id") or ""),
            issue_types=list(dict.fromkeys(name for name in listed if name)),
        )
