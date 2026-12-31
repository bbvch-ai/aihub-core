from typing import Annotated, Any

from pydantic import Field

from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_confirmation_request_event import (
    HumanInTheLoopConfirmationRequestEvent,
)
from swiss_ai_hub.core.events.agent.tool_loop.tool_approval_choice import ToolApprovalChoice


class ToolApprovalRequestEvent(HumanInTheLoopConfirmationRequestEvent):
    """Asks the user to approve a tool call before it runs; chat clients show it as a yes/no confirmation, or let the
    user pick one of its choices when it offers some."""

    tool_call_id: Annotated[str, Field(description="The call awaiting approval.")]
    name: Annotated[str, Field(description="The tool the model wants to run.")]
    arguments: Annotated[dict[str, Any], Field(description="The arguments the model passed.")] = {}
    kind: Annotated[str, Field(description="Whether the loop runs it or a capability does.")]
    cite_sources: Annotated[bool, Field(description="Whether the tool tells the model to cite what it returns.")] = True
    purpose: Annotated[
        str | None,
        Field(
            description=(
                "What the call is for in the model's own words, labelled as such for the user, on one line; it "
                "decides nothing."
            )
        ),
    ] = None
    choices: Annotated[
        list[ToolApprovalChoice],
        Field(
            description=(
                "The ways the user may approve the call when an approval can carry over to later calls; empty for a "
                "plain yes/no."
            )
        ),
    ] = []
    covers: Annotated[
        str | None,
        Field(
            description=(
                "The other tools the remembering choice also lets through, as a sentence in the run's locale for the "
                "client to show beside the choices; none when it covers no other tool."
            )
        ),
    ] = None
