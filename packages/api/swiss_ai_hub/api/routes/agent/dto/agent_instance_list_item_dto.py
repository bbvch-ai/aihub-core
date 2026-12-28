from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence import AgentClassEntity, AgentInstanceSummary

from swiss_ai_hub.api.routes.agent.dto.agent_config_dto import AgentConfigDTO


class AgentInstanceListItemDTO(BaseModel):
    """An agent instance as a list shows it: what its card needs, without its class's form, events and graph.

    Those are the same for every instance of a class, and building them once per instance made the list grow by
    megabytes and seconds with every instance. The single-instance endpoint still returns them.
    """

    agent_class: Annotated[str, Field(description="The agent's class identifier (e.g., 'my_agent_class').")]
    agent_id: Annotated[str, Field(description="Unique identifier for the agent instance (e.g., 'agent_123').")]
    agent_config: Annotated[
        AgentConfigDTO, Field(description="Name, description and icon of the agent instance, without a form.")
    ]
    is_conversational: Annotated[
        bool, Field(description="Whether the agent can participate in a chat-based conversation")
    ]
    is_schedulable: Annotated[
        bool, Field(description="Whether the agent can be run automatically on a cron schedule")
    ] = False
    supports_response_schema: Annotated[
        bool,
        Field(description="Whether the agent answers in the JSON shape a message's `response_schema` asks for"),
    ] = False
    is_online: Annotated[bool, Field(description="Indicates whether the agent is online and reachable.")]

    @classmethod
    def from_class_and_summary(
        cls, class_entity: AgentClassEntity, summary: AgentInstanceSummary, t: LocaleHandler, *, is_online: bool
    ) -> Self:
        return cls(
            agent_class=summary.agent_class,
            agent_id=summary.agent_id,
            agent_config=AgentConfigDTO(
                agent_id=summary.agent_id,
                name=t.extract_required(summary.name, field_name="agent.name"),
                description=t.extract_required(summary.description, field_name="agent.description"),
                icon=summary.icon,
            ),
            is_conversational=class_entity.is_conversational,
            is_schedulable=class_entity.is_schedulable,
            supports_response_schema=class_entity.supports_response_schema,
            is_online=is_online,
        )
