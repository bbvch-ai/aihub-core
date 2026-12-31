from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument


class ScheduleTargetDTO(BaseModel):
    """An agent profile the caller may aim a schedule at."""

    agent_class: Annotated[str, Field(description="Class of the profile.")]
    agent_id: Annotated[str, Field(description="Id of the profile.")]
    agent_name: Annotated[str, Field(description="Name of the profile, in the request's locale.")]

    @classmethod
    def from_profile(cls, profile: AgentConfigEntityDocument, t: LocaleHandler) -> Self:
        return cls(agent_class=profile.agent_class, agent_id=profile.agent_id, agent_name=t.extract(profile.name))
