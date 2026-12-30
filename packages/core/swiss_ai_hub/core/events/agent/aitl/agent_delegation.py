from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.events.agent.aitl.agent_delegation_deadline import AgentDelegationDeadline
from swiss_ai_hub.core.topics.agents.agent_instance_topic import AgentInstanceTopic


class AgentDelegation(BaseModel):
    """
    Who started a run through `AgentInTheLoop`, carried on the delegated run's start event.

    The delegated run's dispatcher answers the caller from it when the run stops or fails, through JetStream, so the
    answer survives a restart of either side. Its `depth` lets a caller stop a chain of delegations from growing;
    nothing here enforces a limit, so a step that delegates by hand bounds its own chain.
    """

    caller: Annotated[AgentInstanceTopic, Field(description="The delegating run, where the answer is published.")]
    request_event_id: Annotated[str, Field(description="`event_id` of the caller's `AgentInTheLoopRequestEvent`.")]
    depth: Annotated[int, Field(ge=1, description="1 for a run delegated to by a run nobody delegated to, and so on.")]
    response_event_names: Annotated[
        list[str],
        Field(
            min_length=1,
            description="The caller's response event and its parents, most specific first: the delegate publishes "
            "its answer under them, as the caller's steps match answers by class and the delegate need not know it.",
        ),
    ]
    exception_event_names: Annotated[
        list[str],
        Field(min_length=1, description="The same for the caller's exception event."),
    ]
    tool_call_id: Annotated[
        str | None, Field(description="The caller's tool call, under which this run's progress is shown.")
    ] = None
    deadline: Annotated[
        AgentDelegationDeadline | None,
        Field(description="The caller's deadline, when this run's progress pushes it back; None when it is fixed."),
    ] = None
