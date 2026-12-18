from typing import Annotated, Any

from pydantic import BaseModel, Field

from swiss_ai_hub.core.i18n.locale_string import LocaleString


class AgentInstanceConfigSummary(BaseModel):
    """A profile's name and raw configuration, for a hub-wide read that needs `config_data` but none of the form,
    event or masking work of building the full profile."""

    agent_class: str
    agent_id: str
    name: Annotated[LocaleString, Field(description="Name of the agent, used for display in the UI.")]
    config_data: Annotated[dict[str, Any], Field(description="The stored configuration, secrets still encrypted.")]
