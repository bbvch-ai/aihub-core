from typing import Annotated

from pydantic import Field
from swiss_ai_hub.core.events.agent import StopEvent


class WorkerStopEvent(StopEvent):
    result: Annotated[int, Field(description="The final result produced by the worker agent")]

    def answer_text(self) -> str:
        """What a model that asked the worker as a tool reads."""
        return f"The doubled number is {self.result}."
