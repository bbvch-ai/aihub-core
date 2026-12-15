import logging
from typing import Annotated, Self

from pydantic import BaseModel, Field, PrivateAttr

from swiss_ai_hub.api.routes.agent.dto.minimal_agent_instance_dto import MinimalAgentInstanceDTO
from swiss_ai_hub.api.routes.thread.dto.statistics.display_statistics import DisplayStatistics
from swiss_ai_hub.api.routes.user.dto.minimal_user_dto import MinimalUserDTO

logger = logging.getLogger(__name__)


class ThreadDTO(BaseModel):
    """Thread information and statistics for API response."""

    # Basic thread information
    id: Annotated[str, Field(description="The thread ID")]
    name: Annotated[str, Field(description="User given name of thread")]
    users: Annotated[list[MinimalUserDTO], Field(description="List of users in thread")]
    agents: Annotated[
        list[MinimalAgentInstanceDTO], Field(description="List of agents initially associated with thread")
    ]
    created_at: Annotated[str, Field(description="Date at which thread was created (ISO format string)")]

    process_class: Annotated[str | None, Field(description="Class of the process that generated the thread")] = None
    process_id: Annotated[str | None, Field(description="ID of the process that generated the thread")] = None
    process_walkthrough_id: Annotated[
        str | None, Field(description="ID of the walkthrough that generated the thread")
    ] = None

    # Aggregated Event statistics for the whole thread
    num_events: Annotated[int, Field(description="Total number of events in the thread")] = 0
    num_turns: Annotated[int, Field(description="Number of turns (StartEvent count)")] = 0
    has_pending: Annotated[
        bool, Field(description="Thread has more StartEvent than StopEvent+ExceptionEvent overall")
    ] = False
    has_errors: Annotated[bool, Field(description="There are ExceptionEvent in the thread")] = False
    has_timeouts: Annotated[bool, Field(description="A human, agent or bot did not answer a request in time")] = False
    is_hitl: Annotated[bool, Field(description="There are HumanInTheLoopRequest events present")] = False
    open_hitl: Annotated[bool, Field(description="More HumanInTheLoopRequest than Response overall")] = False
    is_bitl: Annotated[bool, Field(description="There are BotInTheLoopRequest events present")] = False
    open_bitl: Annotated[bool, Field(description="More BotInTheLoopRequest than Response overall")] = False
    is_aitl: Annotated[bool, Field(description="There are AgentInTheLoopRequest events present")] = False
    open_aitl: Annotated[bool, Field(description="More AgentInTheLoopRequest than Response overall")] = False

    # Overall Timing fields for the thread
    first_interaction: Annotated[
        str | None, Field(description="Date of oldest event in thread (ISO format string)")
    ] = None
    latest_interaction: Annotated[
        str | None, Field(description="Date of newest event in thread (ISO format string)")
    ] = None
    duration: Annotated[float | None, Field(description="Overall duration of interactions in seconds")] = None

    # Enhanced statistics / Contents
    displays: Annotated[
        list[DisplayStatistics], Field(description="Displays in this thread, sorted by start time")
    ] = []
    participating_agents: Annotated[
        list[MinimalAgentInstanceDTO], Field(description="All unique agents that participated in the thread's events")
    ] = []
    llm_cost: Annotated[float, Field(description="Total LLM cost of the thread")] = 0.0

    _stored_agents: list[tuple[str, str]] | None = PrivateAttr(default=None)

    def with_stored_agents(self, agents: list[tuple[str, str]]) -> Self:
        """Keeps every ``(agent_class, agent_id)`` the stored thread holds, which ``stored_agents`` answers."""
        self._stored_agents = agents
        return self

    @property
    def stored_agents(self) -> list[tuple[str, str]]:
        """Every agent of the stored thread. ``agents`` leaves out those whose configuration could not be loaded,
        such as a deleted agent, yet an API token's scope must still cover them to reach the thread. A DTO built
        without them raises rather than fall back to ``agents``, which would let such a thread past a scope."""
        if self._stored_agents is None:
            raise ValueError("ThreadDTO was built without its stored agents; call with_stored_agents")
        return self._stored_agents
