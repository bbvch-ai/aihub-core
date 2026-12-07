from typing import Annotated, Any

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.tool_loop.tool_approval_policy import ToolApprovalPolicy


class OfferedAgent(BaseModel):
    """An agent offered to the model in this run under a tool name; calls resolve their target from it alone.

    A conversational agent is asked with a message; a structured one is started with one of its own start events,
    each offered as a tool of its own, with the inputs that event's published schema asks for."""

    tool_name: Annotated[str, Field(description="The tool the model calls the agent by.")]
    agent_class: Annotated[str, Field(description="The agent's class.")]
    agent_id: Annotated[str, Field(description="The agent's profile.")]
    name: Annotated[LocaleString, Field(description="The profile's name.")]
    approval: Annotated[ToolApprovalPolicy, Field(description="When a call needs the user's approval.")]
    event_name: Annotated[
        str | None, Field(description="The start event a call sends; none for a message to a conversational agent.")
    ] = None
    event_parents: Annotated[list[str], Field(description="The start event's parent event names.")] = []
    input_schema: Annotated[
        dict[str, Any] | None,
        Field(description="What the start event takes from an API caller, which the model's arguments must match."),
    ] = None

    @property
    def label(self) -> LocaleString:
        """The profile's name with its class and id: names repeat across profiles, and ids across classes."""
        return LocaleString(
            **{
                locale: f"{self.name.in_locale(locale) or self.agent_id} ({self.agent_class}/{self.agent_id})"
                for locale in LocaleString.model_fields
            }
        )

    @property
    def is_structured(self) -> bool:
        return self.event_name is not None
