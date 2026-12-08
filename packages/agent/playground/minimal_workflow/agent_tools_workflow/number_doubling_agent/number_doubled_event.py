from typing import Annotated

from pydantic import Field
from swiss_ai_hub.core.events.agent import StopEvent


class NumberDoubledEvent(StopEvent):
    """A typed result without answer text: a model that asked for it reads its fields as JSON."""

    result: Annotated[int, Field(description="The doubled number.")]
