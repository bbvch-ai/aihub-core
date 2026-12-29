from collections.abc import Collection
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class JiraJqlFunction(BaseModel):
    """A function a condition calls, e.g. `updatedBy("Anna")`."""

    model_config = ConfigDict(frozen=True)

    name: Annotated[str, Field(description="As written; Jira ignores the case.")]
    has_argument: Annotated[bool, Field(description="Whether anything stands in its parentheses.")]

    def is_one_of(self, names: Annotated[Collection[str], "Functions in small letters"]) -> bool:
        return self.name.lower() in names
