from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeKind, NoticeSeverity


class AihubNotice(BaseModel):
    """A notice in a chat completion's `aihub_notices`: something the user must know about how the answer came about,
    kept out of the answer's `content` so a client can show it apart, or leave it out."""

    kind: Annotated[NoticeKind, Field(description="What the notice is about.")]
    severity: Annotated[NoticeSeverity, Field(description="How a client styles it.")]
    message: Annotated[str, Field(description="One line saying what happened, in the request's locale.")]
    items: Annotated[list[str], Field(description="The resources concerned, by the names the user knows.")] = []
    hint: Annotated[str | None, Field(description="What the user can do about it.")] = None

    @classmethod
    def from_event(cls, event: NoticeEvent) -> Self:
        return cls(kind=event.kind, severity=event.severity, message=event.message, items=event.items, hint=event.hint)

    @staticmethod
    def all_of(events: list[NoticeEvent]) -> list[dict]:
        return [AihubNotice.from_event(event).model_dump(mode="json") for event in events]
