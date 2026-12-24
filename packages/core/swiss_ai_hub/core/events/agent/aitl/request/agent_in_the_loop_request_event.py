from typing import Annotated, ClassVar, Self

from pydantic import Field, PrivateAttr, model_validator

from swiss_ai_hub.core.events.agent.aitl.exception.agent_in_the_loop_exception_event import (
    AgentInTheLoopExceptionEvent,
)
from swiss_ai_hub.core.events.agent.aitl.response.agent_in_the_loop_response_event import (
    AgentInTheLoopResponseEvent,
)
from swiss_ai_hub.core.events.agent.aitl.timeout.agent_in_the_loop_timeout_event import AgentInTheLoopTimeoutEvent
from swiss_ai_hub.core.events.agent.control.control_event import ControlEvent
from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
from swiss_ai_hub.core.events.agent.display.display_event import DisplayEvent
from swiss_ai_hub.core.events.agent.user.user_message_event import UserMessageEvent
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.topics.agents.agent_instance_topic import AgentInstanceTopic
from swiss_ai_hub.core.topics.agents.partial_agent_topic import PartialAgentTopic


class AgentInTheLoopRequestEvent(DisplayEvent, ControlEvent):
    """
    An event delegating a task to another agent at a specific point in a workflow.

    ### Why AgentInTheLoopRequestEvent?
    In automated workflows, certain tasks may require specialized capabilities from other agents. This event:
    - Is a `DisplayEvent`, so the delegation can be monitored in user interfaces
    - Carries a start event that initiates the other agent's task
    - Manages context sharing between agents (thread, display, run IDs)
    - Handles both successful responses and exceptions from the delegated agent
    """

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.aitl_request_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.aitl_request_event.description"
    )

    _response: type[AgentInTheLoopResponseEvent] | None = PrivateAttr(None)
    _exception: type[AgentInTheLoopExceptionEvent] | None = PrivateAttr(None)
    _timeout: type[AgentInTheLoopTimeoutEvent] | None = PrivateAttr(None)

    start_event: Annotated[
        StartEvent | UserMessageEvent,
        Field(description="The event that will be sent to the other agent to initiate its task."),
    ]
    other_agent_topic: Annotated[
        PartialAgentTopic | AgentInstanceTopic,
        Field(
            description="A partial or full agent topic specifying the target agent and event routing, "
            "ensuring the task is delegated to the correct agent.",
        ),
    ]
    share_thread_id: Annotated[
        bool, Field(description="Whether to share the conversation thread context with the other agent.")
    ] = True
    share_display_id: Annotated[
        bool, Field(description="Whether to share the display context with the other agent for UI consistency.")
    ] = True
    tool_call_id: Annotated[
        str | None,
        Field(description="The tool call the delegation answers, when a model chose it in a tool loop."),
    ] = None
    timeout_seconds: Annotated[
        float | None,
        Field(
            gt=0,
            le=AgentInTheLoopTimeoutEvent.MAX_TIMEOUT_SECONDS,
            description="How long to wait for the delegated agent before the run receives an "
            "`AgentInTheLoopTimeoutEvent` instead. `None` (the default) waits for as long as the run lives, which "
            "suits a chat-facing delegation, where a deadline would only turn a slow answer into a wrong one.",
        ),
    ] = None
    max_timeout_seconds: Annotated[
        float | None,
        Field(
            gt=0,
            le=AgentInTheLoopTimeoutEvent.MAX_TIMEOUT_SECONDS,
            description="When set, everything the delegated agent shows while it works starts `timeout_seconds` anew, "
            "up to this long in total: an agent with much to do is waited for, one that hangs is not. `None` (the "
            "default) keeps `timeout_seconds` fixed.",
        ),
    ] = None

    def __init__(
        self,
        response: type[AgentInTheLoopResponseEvent] | None = None,
        exception: type[AgentInTheLoopExceptionEvent] | None = None,
        timeout: type[AgentInTheLoopTimeoutEvent] | None = None,
        **data,
    ):
        super().__init__(**data)
        self._response = response
        self._exception = exception
        self._timeout = timeout

    @model_validator(mode="after")
    def _maximum_covers_the_timeout(self) -> Self:
        """A shorter maximum would let the first sign of progress end the wait earlier than silence does."""
        if self.max_timeout_seconds is None:
            return self
        if self.timeout_seconds is None or self.max_timeout_seconds < self.timeout_seconds:
            raise ValueError("max_timeout_seconds needs a timeout_seconds that is not longer than it")
        return self

    @property
    def response(self) -> type[AgentInTheLoopResponseEvent] | None:
        return self._response

    @property
    def exception(self) -> type[AgentInTheLoopExceptionEvent] | None:
        return self._exception

    def timed_out(self) -> AgentInTheLoopTimeoutEvent:
        """What the run receives at this request's deadline: the asking helper's timeout class, else the base one."""
        if self.timeout_seconds is None:
            raise ValueError(f"{self.event_name} {self.event_id} has no timeout, so it never times out")
        timeout_class = self._timeout or AgentInTheLoopTimeoutEvent
        return timeout_class(request_event_id=self.event_id, timeout_seconds=self.timeout_seconds)
