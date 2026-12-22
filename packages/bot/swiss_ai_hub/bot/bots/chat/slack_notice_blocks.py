import re
from typing import Any

from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeSeverity

SLACK_SECTION_TEXT_LIMIT = 3000
SLACK_MESSAGE_BLOCK_LIMIT = 50
MARKDOWN_HEADING = re.compile(r"^#{1,6}[ \t]([^\n]*)$", re.MULTILINE)
MARKDOWN_ITALIC = re.compile(r"(?<![*\w])\*(?![*\s])([^*\n]+?)(?<![*\s])\*(?![*\w])")
MARKDOWN_BOLD = re.compile(r"\*\*(.+?)\*\*")
MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
MARKDOWN_CODE = re.compile(r"(```(?:[^`]|`(?!``))*(?:```|\Z)|`[^`\n]+`)")


class SlackNoticeBlocks:
    """
    Slack blocks for an answer and its notices: the answer in sections, each notice in a context block after it.

    Slack shows only the blocks of a message that has them, so the answer must be among them; its plain text stays the
    notification fallback.
    """

    @staticmethod
    def blocks(answer: str, notices: list[NoticeEvent]) -> list[dict[str, Any]]:
        """An answer too long for Slack's block limit keeps its sections and gets its notices as one last section."""
        sections = [
            {"type": "section", "text": {"type": "mrkdwn", "text": part}}
            for part in SlackNoticeBlocks._parts(SlackNoticeBlocks.mrkdwn(answer))
        ]
        contexts = [SlackNoticeBlocks._context(notice) for notice in notices]
        if len(sections) + len(contexts) <= SLACK_MESSAGE_BLOCK_LIMIT:
            return sections + contexts
        notice_text = "\n\n".join(SlackNoticeBlocks._as_text(notice) for notice in notices)
        last = {"type": "section", "text": {"type": "mrkdwn", "text": notice_text[:SLACK_SECTION_TEXT_LIMIT]}}
        return [*sections[: SLACK_MESSAGE_BLOCK_LIMIT - 2], {"type": "divider"}, last]

    @staticmethod
    def mrkdwn(markdown: str) -> str:
        """Slack reads `&`, `<` and `>` as markup, so they are escaped everywhere; code spans are otherwise kept as
        written, since a `# comment` or `**kwargs` in code is not Markdown."""
        parts = MARKDOWN_CODE.split(markdown)
        return "".join(
            SlackNoticeBlocks.escaped(part) if index % 2 else SlackNoticeBlocks._converted(part)
            for index, part in enumerate(parts)
        )

    @staticmethod
    def _converted(markdown: str) -> str:
        text = SlackNoticeBlocks.escaped(markdown)
        text = MARKDOWN_ITALIC.sub(r"_\1_", text)
        text = MARKDOWN_BOLD.sub(r"*\1*", text)
        text = MARKDOWN_HEADING.sub(lambda heading: f"*{heading.group(1).strip(' \t#')}*", text)
        return MARKDOWN_LINK.sub(r"<\2|\1>", text)

    @staticmethod
    def escaped(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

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
        elements = [{"type": "mrkdwn", "text": f"{icon} *{SlackNoticeBlocks.escaped(notice.message)}*"}]
        if notice.items:
            elements.append({"type": "mrkdwn", "text": SlackNoticeBlocks._item_list(notice.items)})
        if notice.hint:
            elements.append({"type": "mrkdwn", "text": f"_{SlackNoticeBlocks.escaped(notice.hint)}_"})
        return {"type": "context", "elements": elements}

    @staticmethod
    def _item_list(items: list[str]) -> str:
        """Slack refuses the whole message when one text is over 3000 characters, so a longer list ends with the number
        of items left out, written without words because the notice's language is not known here."""
        lines = [f"• {SlackNoticeBlocks.escaped(item)}" for item in items]
        text = "\n".join(lines)
        shown = len(lines)
        while len(text) > SLACK_SECTION_TEXT_LIMIT:
            shown -= 1
            text = "\n".join([*lines[:shown], f"… +{len(lines) - shown}"])
        return text

    @staticmethod
    def _as_text(notice: NoticeEvent) -> str:
        return "\n".join(element["text"] for element in SlackNoticeBlocks._context(notice)["elements"])
