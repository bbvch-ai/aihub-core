from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class ScheduleScopeAgent(BaseModel):
    """One agent profile a personal schedule's runs may reach."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    agent_class: Annotated[str, Field(min_length=1, description="Class of the profile.")]
    agent_id: Annotated[str, Field(min_length=1, description="Id of the profile.")]
