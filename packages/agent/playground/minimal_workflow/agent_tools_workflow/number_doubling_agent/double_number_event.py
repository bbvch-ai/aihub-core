from typing import Annotated

from pydantic import Field
from swiss_ai_hub.core.events.agent import StartEvent


class DoubleNumberEvent(StartEvent):
    """Doubles a whole number."""

    number: Annotated[int, Field(description="The number to double.")]
