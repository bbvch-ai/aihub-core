from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.capabilities.agent_tools.offered_agent import OfferedAgent


class AgentToolOffer(BaseModel):
    """One tool the model is offered for an agent: the record a call resolves against, and how the tool reads."""

    offered: Annotated[OfferedAgent, Field(description="What a call to the tool starts.")]
    description: Annotated[LocaleString, Field(description="The profile's description.")]
    purpose: Annotated[str | None, Field(description="What the start event says it is for, for a structured agent.")]
