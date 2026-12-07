from typing import ClassVar

from swiss_ai_hub.core.events.agent import LLMStopEvent, UserMessageEvent
from swiss_ai_hub.core.i18n import LocaleString

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities import AgentTools, ToolLoop
from swiss_ai_hub.agent.workflow.decorators.step import step


class AgentAskingAssistant(Agent):
    """The model answers itself, asking any other agent the user may use as a tool when it needs one."""

    name: ClassVar[LocaleString] = LocaleString(en="Agent Asking Assistant")
    description: ClassVar[LocaleString] = LocaleString(en="Asks the other agents you may use when it needs them.")
    icon: ClassVar[str] = "mage:robot"
    tools = ToolLoop.over(AgentTools)

    @step()
    async def loop_step(self, event: UserMessageEvent) -> ToolLoop.RunRequest:
        return AgentAskingAssistant.tools.run(event.messages)

    @step()
    async def answer_step(self, finished: ToolLoop.Finished) -> LLMStopEvent:
        return LLMStopEvent(
            input_messages=finished.answer.input_messages,
            output_messages=finished.answer.output_messages,
            chat_model_name=finished.answer.chat_model_name,
        )
