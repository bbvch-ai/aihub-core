from typing import Annotated

from pydantic import BaseModel, Field


class ToolApprovalChoice(BaseModel):
    """One way the user may approve a tool call, as the request offers it: for this call only, or for later calls
    too."""

    label: Annotated[str, Field(description="The choice in the user's words, in the run's locale.")]
    remember: Annotated[
        bool, Field(description="Whether choosing it lets later calls through, as the label says, without asking.")
    ]
