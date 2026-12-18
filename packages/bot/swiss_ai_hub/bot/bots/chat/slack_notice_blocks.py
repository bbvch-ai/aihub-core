import re
from typing import Any

from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeSeverity

SLACK_SECTION_TEXT_LIMIT = 3000
MARKDOWN_BOLD = re.compile(r"\*\*(.+?)\*\*")
MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


class SlackNoticeBlocks:
    """
    Slack blocks for an answer and its notices: the answer in sections, each notice in a context block after it.

    Slack shows only the blocks of a message that has them, so the answer must be among them; its plain text stays the
    notification fallback.
    """

    @staticmethod
    def blocks(answer: str, notices: list[NoticeEvent]) -> list[dict[str, Any]]:
        sections = [
            {"type": "section", "text": {"type": "mrkdwn", "text": part}}
            for part in SlackNoticeBlocks._parts(SlackNoticeBlocks.mrkdwn(answer))
        ]
        return sections + [SlackNoticeBlocks._context(notice) for notice in notices]

    @staticmethod
    def mrkdwn(markdown: str) -> str:
        return MARKDOWN_LINK.sub(r"<\2|\1>", MARKDOWN_BOLD.sub(r"*\1*", markdown))

    @staticmethod
    def _parts(text: str) -> list[str]:
        """Slack refuses a section over 3000 characters, so a long answer is cut at line ends into several."""
        parts: list[str] = []
        current = ""
        for line in text.splitlines(keepends=True):
            if current and len(current) + len(line) > SLACK_SECTION_TEXT_LIMIT:
                parts.append(current)
                current = ""
            while len(line) > SLACK_SECTION_TEXT_LIMIT:
                parts.append(line[:SLACK_SECTION_TEXT_LIMIT])
                line = line[SLACK_SECTION_TEXT_LIMIT:]
            current += line
        return [part for part in [*parts, current] if part.strip()]

    @staticmethod
    def _context(notice: NoticeEvent) -> dict[str, Any]:
        icon = ":warning:" if notice.severity == NoticeSeverity.WARNING else ":information_source:"
        elements = [{"type": "mrkdwn", "text": f"{icon} *{notice.message}*"}]
        if notice.items:
            elements.append({"type": "mrkdwn", "text": "\n".join(f"• {item}" for item in notice.items)})
        if notice.hint:
            elements.append({"type": "mrkdwn", "text": f"_{notice.hint}_"})
        return {"type": "context", "elements": elements}
