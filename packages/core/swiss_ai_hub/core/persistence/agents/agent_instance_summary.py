from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.i18n.locale_string import LocaleString


class AgentInstanceSummary(BaseModel):
    """What listing, sorting and access-checking a profile needs, so a hub-wide read leaves `config_data` in storage."""

    agent_class: str
    agent_id: str
    name: Annotated[LocaleString, Field(description="Name of the agent, used for display in the UI.")]
    description: Annotated[LocaleString, Field(description="Description of the agent's purpose or functionality.")]
    icon: Annotated[str, Field(description="Icon representing the agent, e.g., 'meteor-icons:robot'.")]
