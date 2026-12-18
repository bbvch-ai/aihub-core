from typing import Any

from microsoft_agents.activity import Attachment
from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeSeverity

ADAPTIVE_CARD_CONTENT_TYPE = "application/vnd.microsoft.card.adaptive"


class TeamsNoticeCard:
    """
    An Adaptive Card holding a run's notices, one container each, sent along with the answer text.

    The answer stays the message's text: Teams renders text with fuller markdown (headings, code, tables) than a card's
    TextBlock does.
    """

    @staticmethod
    def attachment(notices: list[NoticeEvent]) -> Attachment:
        return Attachment(
            content_type=ADAPTIVE_CARD_CONTENT_TYPE,
            content={
                "type": "AdaptiveCard",
                "$schema": "https://adaptivecards.io/schemas/adaptive-card.json",
                "version": "1.5",
                "body": [TeamsNoticeCard._container(notice) for notice in notices],
            },
        )

    @staticmethod
    def _container(notice: NoticeEvent) -> dict[str, Any]:
        items: list[dict[str, Any]] = [{"type": "TextBlock", "text": notice.message, "weight": "Bolder", "wrap": True}]
        if notice.items:
            items.append({"type": "TextBlock", "text": "\n".join(f"- {item}" for item in notice.items), "wrap": True})
        if notice.hint:
            items.append({"type": "TextBlock", "text": notice.hint, "isSubtle": True, "separator": True, "wrap": True})
        return {
            "type": "Container",
            "style": "warning" if notice.severity == NoticeSeverity.WARNING else "emphasis",
            "items": items,
        }
