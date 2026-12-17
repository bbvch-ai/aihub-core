import re
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import BaseModel, Field
from swiss_ai_hub.core.jira import JiraTicket

_TAG = re.compile(r"<(/?ticket)", re.IGNORECASE)


class JiraTicketBlock(BaseModel):
    """The selected tickets as the answer model reads them: each whole, between `<TICKET>` tags, nothing clipped.

    A ticket's text could close its own tag and pose as an instruction or as another ticket, so tags inside it are
    taken apart, and attribute values lose their double quotes.
    """

    tickets: Annotated[list[JiraTicket], Field(description="The tickets, in the order they are shown.")]

    @property
    def text(self) -> str:
        return "\n\n".join(self.render(ticket) for ticket in self.tickets)

    def message(self) -> ChatMessage:
        return ChatMessage(role=MessageRole.SYSTEM, content=self.text)

    def is_in(self, text: Annotated[str, "The prompt text the block must be part of"]) -> bool:
        """The whole block, verbatim, and so every ticket's opening tag."""
        return self.text in text and all(self.opening_tag(ticket) in text for ticket in self.tickets)

    @staticmethod
    def opening_tag(ticket: Annotated[JiraTicket, "A ticket"]) -> str:
        return f'<TICKET key="{JiraTicketBlock._attribute(ticket.key)}"'

    @staticmethod
    def render(ticket: Annotated[JiraTicket, "A ticket"]) -> str:
        attributes = " ".join(
            f'{name}="{JiraTicketBlock._attribute(value)}"'
            for name, value in (
                ("url", ticket.url),
                ("type", ticket.issue_type or ""),
                ("status", ticket.status or ""),
            )
        )
        lines = [
            f"{JiraTicketBlock.opening_tag(ticket)} {attributes}>",
            f"Summary: {JiraTicketBlock._data(ticket.summary)}",
        ]
        for label, values in (
            ("Fix versions", ticket.fix_versions),
            ("Labels", ticket.labels),
            ("Components", ticket.components),
        ):
            if values:
                lines.append(f"{label}: {JiraTicketBlock._data(', '.join(values))}")
        if ticket.description.strip():
            lines.extend(["Description:", JiraTicketBlock._data(ticket.description.strip())])
        lines.append("</TICKET>")
        return "\n".join(lines)

    @staticmethod
    def _data(text: str) -> str:
        return _TAG.sub("‹\\1", text)

    @staticmethod
    def _attribute(value: str) -> str:
        return JiraTicketBlock._data(value).replace('"', "'")
