from typing import Annotated

from pydantic import Field

from swiss_ai_hub.api.pagination.page_dto import PageDTO
from swiss_ai_hub.api.routes.agent.dto.agent_instance_list_item_dto import AgentInstanceListItemDTO


class PaginatedAgentInstancesResponse(PageDTO):
    instances: Annotated[list[AgentInstanceListItemDTO], Field(description="The agent instances of the requested page")]
    instance_counts: Annotated[
        dict[str, int],
        Field(description="How many instances match the filters in each agent class, over all pages"),
    ]
