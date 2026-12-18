from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence import AgentClassEntity, AgentInstanceConfigSummary


class AgentInstanceFeaturesDTO(BaseModel):
    """What the discovery sync registers an agent instance with in Langfuse and OpenWebUI, read without building the
    full profile, since the sync runs after every discovery round."""

    agent_class: Annotated[str, Field(description="The agent's class identifier (e.g., 'my_agent_class').")]
    agent_id: Annotated[str, Field(description="Unique identifier for the agent instance (e.g., 'agent_123').")]
    name: Annotated[str, Field(description="The display name of the agent instance.")]
    is_conversational: Annotated[
        bool, Field(description="Whether the agent can participate in a chat-based conversation")
    ]
    supported_features: Annotated[
        list[str],
        Field(description="Chat features the blueprint supports, less those the profile has switched off"),
    ]

    @classmethod
    def from_class_and_summary(
        cls, class_entity: AgentClassEntity, summary: AgentInstanceConfigSummary, t: LocaleHandler
    ) -> Self:
        return cls(
            agent_class=summary.agent_class,
            agent_id=summary.agent_id,
            name=t.extract_required(summary.name, field_name="agent.name"),
            is_conversational=class_entity.is_conversational,
            supported_features=class_entity.features_offered_by(summary.config_data),
        )
