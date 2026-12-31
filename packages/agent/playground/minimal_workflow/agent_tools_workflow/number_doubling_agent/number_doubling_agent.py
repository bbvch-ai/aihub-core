from typing import ClassVar

from swiss_ai_hub.core.i18n import LocaleString

from playground.minimal_workflow.agent_tools_workflow.number_doubling_agent.double_number_event import DoubleNumberEvent
from playground.minimal_workflow.agent_tools_workflow.number_doubling_agent.number_doubled_event import (
    NumberDoubledEvent,
)
from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.workflow.decorators.step import step


class NumberDoublingAgent(Agent):
    """A structured agent: no chat message, one typed start event and a typed result."""

    name: ClassVar[LocaleString] = LocaleString(en="Number Doubling Agent")
    description: ClassVar[LocaleString] = LocaleString(en="Doubles a number it is given.")
    icon: ClassVar[str] = "mdi:calculator"

    @step()
    async def double_step(self, event: DoubleNumberEvent) -> NumberDoubledEvent:
        return NumberDoubledEvent(result=event.number * 2)
