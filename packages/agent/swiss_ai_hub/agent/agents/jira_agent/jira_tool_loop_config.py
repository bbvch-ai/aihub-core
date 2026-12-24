from typing import Annotated

from pydantic import Field

from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_config import ToolLoopConfig


class JiraToolLoopConfig(ToolLoopConfig):
    """The loop's settings with room for whole tickets and for lists of a few hundred."""

    max_result_tokens: Annotated[
        int,
        Field(ge=1, description="A tool result's size in tokens beyond which it is cut; the tools stay below it."),
    ] = 16_000
