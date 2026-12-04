from typing import Annotated, ClassVar, Literal

from pydantic import Field, PrivateAttr

from swiss_ai_hub.core.events.agent.control_and_display_event import ControlAndDisplayEvent
from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_timeout_event import HumanInTheLoopTimeoutEvent
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.topics.agents.agent_instance_topic import AgentInstanceTopic
from swiss_ai_hub.core.topics.agents.partial_agent_topic import PartialAgentTopic

# Type discriminator for HITL request events
HitlRequestType = Literal["input", "confirmation", "chat"]


class HumanInTheLoopRequestEvent(ControlAndDisplayEvent):
    """
    Base event asking a human for input, guidance, or approval at a critical juncture in a workflow.

    Use the specific subclasses:
    - `HumanInTheLoopInputRequestEvent` for free-form text input (popup dialog)
    - `HumanInTheLoopConfirmationRequestEvent` for yes/no confirmation (popup dialog)
    - `HumanInTheLoopChatRequestEvent` for chat-style input (appears as regular message)
    """

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.hitl_request_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.hitl_request_event.description"
    )

    timeout_event_class: ClassVar[type[HumanInTheLoopTimeoutEvent]] = HumanInTheLoopTimeoutEvent
    """The timeout this kind of request ends in, so steps tell timeouts apart by class as they do responses."""

    _timeout: type[HumanInTheLoopTimeoutEvent] | None = PrivateAttr(None)

    question: Annotated[str, Field(description="The query or prompt presented to the human operator.")]
    topic: Annotated[
        PartialAgentTopic | AgentInstanceTopic,
        Field(
            description="A partial or full agent topic specifying the event type and name of the expected response "
            "event, ensuring the correct workflow step resumes once the human replies.",
        ),
    ]
    hitl_type: Annotated[
        HitlRequestType,
        Field(
            description="HITL type: 'input' (free-form text), 'confirmation' (yes/no), 'chat' (chat-style).",
        ),
    ]
    timeout_seconds: Annotated[
        float | None,
        Field(
            gt=0,
            le=HumanInTheLoopTimeoutEvent.MAX_TIMEOUT_SECONDS,
            description="How long to wait for the person's answer before the run receives a "
            "`HumanInTheLoopTimeoutEvent` instead. `None` waits for as long as the run lives.",
        ),
    ] = None

    def __init__(
        self,
        timeout: Annotated[
            type[HumanInTheLoopTimeoutEvent] | None,
            "The asking helper's `timeout`, so a custom helper's steps receive the class they wait for.",
        ] = None,
        **data,
    ):
        super().__init__(**data)
        self._timeout = timeout

    def timed_out(self) -> HumanInTheLoopTimeoutEvent:
        """
        What the run receives at this request's deadline: the asking helper's timeout class, else this kind's. Only
        the instance a step returned knows the helper's, which is the one the dispatcher arms.
        """
        if self.timeout_seconds is None:
            raise ValueError(f"{self.event_name} {self.event_id} has no timeout, so it never times out")
        timeout_class = self._timeout or self.timeout_event_class
        return timeout_class(request_event_id=self.event_id, timeout_seconds=self.timeout_seconds)
