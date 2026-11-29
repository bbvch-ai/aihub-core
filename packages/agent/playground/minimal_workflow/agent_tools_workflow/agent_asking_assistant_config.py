from typing import Self

from swiss_ai_hub.core.agents import AgentConfig

from swiss_ai_hub.agent.capabilities import AgentToolFields, ConversationFields, ToolLoopFields


class AgentAskingAssistantConfig(AgentToolFields, ToolLoopFields, ConversationFields, AgentConfig):
    """The answering model and which agents it may ask; the loop's own settings are published by the runner."""

    @classmethod
    def as_form(cls) -> Self:
        base = AgentConfig.as_form()
        return cls(
            agent_id=base.agent_id,
            name=base.name,
            description=base.description,
            icon=base.icon,
            **cls.conversation_form_elements(),
        )
