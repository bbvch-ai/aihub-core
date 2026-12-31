from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class JiraShownPart(BaseModel):
    """How much of one part of a ticket a call showed the model, of what the call asked for."""

    model_config = ConfigDict(frozen=True)

    key: Annotated[str, Field(description="The ticket.")]
    part: Annotated[str, Field(description="description, comments, related or history.")]
    shown: Annotated[Literal["all", "some", "nothing"], Field(description="How much of it stands in the result.")]
