from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class JiraConditionProblem(BaseModel):
    """Why a condition Jira accepts can still give a wrong number."""

    model_config = ConfigDict(frozen=True)

    kind: Annotated[
        Literal["own_account", "person", "words"],
        Field(description="currentUser() and the like, a person by name, or Jira's own word search."),
    ]
    refusal: Annotated[str, Field(description="For the loop's model: what to do instead.")]
    asks_for_name: Annotated[bool, Field(description="Whether the user can help by giving their own name.")] = False
    note: Annotated[str, Field(description="What to know about the result when the condition runs as typed.")] = ""
