from typing import Annotated, Self, override

from pydantic import Field

from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig


class JiraToolLoopConfig(ToolLoopConfig):
    """The loop's settings with room for whole tickets and for lists of a few hundred. All are fixed in code:
    `as_form` gives plain values, so none of them is published."""

    max_result_tokens: Annotated[
        int,
        Field(ge=1, description="A tool result's size in tokens beyond which it is cut; the tools stay below it."),
    ] = 16_000

    @classmethod
    @override
    def as_form(cls, tool_names: list[str], default_approvals: dict[str, ToolApprovalPolicy]) -> Self:
        return cls()
