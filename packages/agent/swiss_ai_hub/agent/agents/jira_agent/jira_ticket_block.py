import re
from collections import Counter
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import BaseModel, Field
from swiss_ai_hub.core.jira import JiraTicket

_TAG = re.compile(r"<(/?ticket)", re.IGNORECASE)
_NATURAL = re.compile(r"\d+|\D+")
_NO_VALUE = "(none)"


class JiraTicketBlock(BaseModel):
    """The selected tickets as the answer model reads them: each whole, between `<TICKET>` tags, nothing clipped.

    A ticket's text could close its own tag and pose as an instruction or as another ticket, so tags inside it are
    taken apart, and attribute values lose their double quotes. When the condition selects two or more fix versions
    the tickets carry, they are grouped under headings by fix version, then type: asked to compare 0.326 with 0.327
    by type, the model placed tickets under the wrong version or type. A ticket Jira does not count as done is marked,
    since its status name does not say so: the model wrote release notes for an "In Progress" bug as if it were fixed.
    """

    tickets: Annotated[list[JiraTicket], Field(description="The tickets, in the order they are shown.")]
    versions: Annotated[
        list[str], Field(description="The fix versions the condition selects by, as it names them.")
    ] = []

    @property
    def text(self) -> str:
        shown = self._shown_versions()
        if len(shown) < 2:
            return "\n\n".join(self.render(ticket) for ticket in self.tickets)
        return "\n\n".join(self._grouped(shown))

    @property
    def grouped(self) -> bool:
        return len(self._shown_versions()) >= 2

    def message(self) -> ChatMessage:
        return ChatMessage(role=MessageRole.SYSTEM, content=self.text)

    def is_in(self, text: Annotated[str, "The prompt text the block must be part of"]) -> bool:
        """The whole block, verbatim, and so every ticket's opening tag."""
        return self.text in text and all(self.opening_tag(ticket) in text for ticket in self.tickets)

    @property
    def counts(self) -> str:
        """The tickets counted by type and by status, most frequent first, so a count the answer gives is computed
        rather than tallied by the model. Values are taken apart like attributes, since they are Jira's text."""
        by_type = Counter(self._attribute(ticket.issue_type or _NO_VALUE) for ticket in self.tickets)
        by_status = Counter(self._attribute(ticket.status or _NO_VALUE) for ticket in self.tickets)
        return f"By type: {self._tally(by_type)}. By status: {self._tally(by_status)}."

    @property
    def not_done(self) -> list[JiraTicket]:
        """The tickets Jira says are not done; one whose status has no category is not among them."""
        return [ticket for ticket in self.tickets if ticket.done is False]

    @property
    def not_done_by_type(self) -> str:
        """Counted like `counts`, so "how many bugs are fixed" is a subtraction rather than a tally by the model."""
        return self._tally(Counter(self._attribute(ticket.issue_type or _NO_VALUE) for ticket in self.not_done))

    def _shown_versions(self) -> list[str]:
        """The named versions some ticket carries, as Jira spells them, in natural order (0.9 before 0.10). An id
        or a version no ticket carries groups nothing."""
        named = {version.casefold() for version in self.versions}
        spelled: dict[str, str] = {}
        for ticket in self.tickets:
            for version in ticket.fix_versions:
                if version.casefold() in named:
                    spelled.setdefault(version.casefold(), version)
        return sorted(spelled.values(), key=self._natural)

    def _grouped(self, shown: list[str]) -> list[str]:
        """One group per version, then one per set of shown versions a ticket carries together, then the tickets
        carrying none; within each, one heading per type, most frequent first. Each ticket appears once."""
        folded = [version.casefold() for version in shown]
        groups: dict[tuple[int, ...], list[JiraTicket]] = {}
        for ticket in self.tickets:
            carried = {version.casefold() for version in ticket.fix_versions}
            groups.setdefault(tuple(i for i, version in enumerate(folded) if version in carried), []).append(ticket)
        parts = []
        for key in sorted(groups, key=self._group_order):
            label = self._data(self._label(key, shown))
            parts.append(f"## {label} ({len(groups[key])})")
            by_type = Counter(ticket.issue_type or _NO_VALUE for ticket in groups[key])
            for issue_type, count in sorted(by_type.items(), key=lambda item: (-item[1], item[0])):
                parts.append(f"### {label} · {self._data(issue_type)} ({count})")
                members = [ticket for ticket in groups[key] if (ticket.issue_type or _NO_VALUE) == issue_type]
                parts.extend(self.render(ticket) for ticket in sorted(members, key=self._position))
        return parts

    @staticmethod
    def _group_order(key: tuple[int, ...]) -> tuple[int, tuple[int, ...]]:
        """Single versions first, then versions carried together, then the tickets carrying none."""
        if len(key) == 1:
            return 0, key
        if key:
            return 1, key
        return 2, key

    @staticmethod
    def _label(key: tuple[int, ...], shown: list[str]) -> str:
        match key:
            case (index,):
                return f"Fix version {shown[index]}"
            case ():
                return f"None of {', '.join(shown)}"
            case _:
                return f"Fix versions {', '.join(shown[index] for index in key)}"

    @staticmethod
    def _position(ticket: JiraTicket) -> tuple[str, int, str]:
        number = ticket.key.rpartition("-")[2]
        return ticket.project, int(number) if number.isdigit() else 0, ticket.key

    @staticmethod
    def _natural(version: str) -> list[tuple[int, int | str]]:
        return [(0, int(part)) if part.isdigit() else (1, part.casefold()) for part in _NATURAL.findall(version)]

    @staticmethod
    def _tally(counted: Counter[str]) -> str:
        ordered = sorted(counted.items(), key=lambda item: (-item[1], item[0]))
        return ", ".join(f"{value} {count}" for value, count in ordered)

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
                *([("done", "no")] if ticket.done is False else []),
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
