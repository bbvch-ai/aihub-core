from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field


class JiraStatus(BaseModel):
    """One status with the category that says what it means; two statuses of one name are told apart by their id."""

    model_config = ConfigDict(frozen=True)

    id: Annotated[str, Field(description="Jira's status id, which a change history also gives.")]
    name: Annotated[str, Field(description="The workflow's own name, e.g. Ready for test.")]
    category: Annotated[
        str | None, Field(description="Jira's category key: new, indeterminate or done; undefined or None without one.")
    ] = None
    category_name: Annotated[
        str | None, Field(description="The category as Jira shows it and JQL accepts it, e.g. In Progress.")
    ] = None

    @classmethod
    def from_answer(cls, answer: Annotated[dict[str, Any], "A status of a ticket or of Jira's status list"]) -> Self:
        category = answer.get("statusCategory") or {}
        return cls(
            id=str(answer["id"]), name=answer["name"], category=category.get("key"), category_name=category.get("name")
        )

    @property
    def done(self) -> bool | None:
        """None when Jira gives no category: such a status counts as neither open nor done."""
        return {"done": True, "new": False, "indeterminate": False}.get(self.category or "")
