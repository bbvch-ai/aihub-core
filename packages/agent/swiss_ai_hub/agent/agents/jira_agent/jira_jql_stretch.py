from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class JiraJqlStretch(BaseModel):
    """A part of a message that reads as JQL."""

    model_config = ConfigDict(frozen=True)

    condition: Annotated[str, Field(description="Character for character as typed, without ORDER BY.")]
    start: Annotated[int, Field(description="Where it begins in the message.")]
    end: Annotated[int, Field(description="Where the message goes on, after an ORDER BY.")]
    ordered: Annotated[bool, Field(description="Whether an ORDER BY followed it.")] = False
