from typing import ClassVar, Literal

from swiss_ai_hub.core.events.agent.hitl.request.human_in_the_loop_request_event import (
    HumanInTheLoopRequestEvent,
)
from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_confirmation_timeout_event import (
    HumanInTheLoopConfirmationTimeoutEvent,
)
from swiss_ai_hub.core.events.agent.hitl.timeout.human_in_the_loop_timeout_event import HumanInTheLoopTimeoutEvent
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class HumanInTheLoopConfirmationRequestEvent(HumanInTheLoopRequestEvent):
    """Request yes/no confirmation from a human operator."""

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.hitl_confirmation_request_event.name"
    )
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.hitl_confirmation_request_event.description"
    )

    hitl_type: Literal["confirmation"] = "confirmation"

    timeout_event_class: ClassVar[type[HumanInTheLoopTimeoutEvent]] = HumanInTheLoopConfirmationTimeoutEvent
