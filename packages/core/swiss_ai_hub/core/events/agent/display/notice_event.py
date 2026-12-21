from typing import Annotated, ClassVar

from pydantic import Field

from swiss_ai_hub.core.events.agent.display.display_event import DisplayEvent
from swiss_ai_hub.core.events.agent.display.notice_kind import NoticeKind
from swiss_ai_hub.core.events.agent.display.notice_severity import NoticeSeverity
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class NoticeEvent(DisplayEvent):
    """Something the user must know about how an answer came about, such as knowledge left out for lack of access.

    Chat clients show it apart from the answer text: written into the answer as a chunk, people read it as what the
    model said, and the answer then repeated it in other words.
    """

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.notice_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.notice_event.description")

    kind: Annotated[NoticeKind, Field(description="What the notice is about.")]
    severity: Annotated[NoticeSeverity, Field(description="How a client styles the notice.")] = NoticeSeverity.INFO
    message: Annotated[str, Field(description="One line in the run's locale saying what happened.")]
    items: Annotated[list[str], Field(description="The resources concerned, by the names the user knows them by.")] = []
    hint: Annotated[str | None, Field(description="What the user can do about it, in the run's locale.")] = None
