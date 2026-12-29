import re
from collections.abc import Callable, Sequence
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraHistoryEntry, JiraPerson, JiraRelatedTicket, JiraTicketDetails, JiraTicketPart

from swiss_ai_hub.agent.agents.jira_agent.jira_done_count import JiraDoneCount
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField

_F = JiraFieldName
_SIDES = {True: "done", False: "open", None: "unknown"}
_TICKET_TAG = re.compile(r"<(/?ticket)", re.IGNORECASE)


class JiraTicketDetailsBlock(BaseModel):
    """One whole ticket as marked data for the loop's model: its fields and description, the parts asked for as far as
    they fit, and what was not loaded. Text of a ticket cannot close the block it stands in."""

    DESCRIPTION: ClassVar[str] = "description"
    CUT_MARGIN: ClassVar[int] = 200
    TAG_TOKENS: ClassVar[int] = 40

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    ticket: Annotated[JiraTicketDetails, Field(description="The ticket.")]
    include: Annotated[list[JiraTicketPart], Field(description="The parts asked for, empty for the description only.")]
    time_zone: Annotated[str, Field(description="The zone every time is in.")]
    latest_change_above: Annotated[bool, Field(description="Whether a list above the tickets has the latest change.")]
    counter: Annotated[Callable[[str], list[int]], Field(description="The model's tokenizer.")]
    extra: Annotated[
        list[JiraSprintField | JiraExtraField], Field(description="Sprint, story points and additional fields.")
    ] = []

    @property
    def asked(self) -> list[str]:
        return [*self.include] or [self.DESCRIPTION]

    def fits(self, room: Annotated[int, "Tokens left in the result"]) -> bool:
        """Whether the ticket itself, without comments and history, can stand in the result."""
        return self._size_of([*self._fixed, *self._not_loaded]) <= room

    def shown(
        self,
        room: Annotated[int, "Tokens left in the result"],
        share: Annotated[int, "Tokens this ticket should not go beyond with comments and history"],
    ) -> tuple[str, list[JiraShownPart]]:
        """The text, and how much of what was asked for stands in it. A ticket too long for the whole room is cut."""
        whole = self.fits(room)
        lines = list(self._fixed) if whole else self._cut(room)
        size = self._size_of([*lines, *self._not_loaded])
        fixed = "all" if whole else "some"
        parts = [self._part(name, fixed) for name in (self.DESCRIPTION, JiraTicketPart.RELATED) if name in self.asked]
        for part, title, entries in self._listed:
            kept, size = self._fitting(entries, size, max(size, share))
            lines += [title if entries else f"{title} (none)", *(line for entry in kept for line in entry)]
            lines += self._left_out(part, len(kept), len(entries))
            parts.append(self._part(part, self._how_much(part, len(kept), len(entries))))
        body = _TICKET_TAG.sub(r"‹\1", "\n".join([*lines, *self._not_loaded]))
        return f'<TICKET key="{self.ticket.key}" url="{self.ticket.overview.url}">\n{body}\n</TICKET>', parts

    def only_latest_change(self) -> list[JiraShownPart]:
        """For a ticket that did not fit: with the list above its history is not unread, and a part it does not have is
        not missing."""
        if not self.latest_change_above:
            return [self._part(part, "nothing") for part in self.asked]
        shown = {
            JiraTicketPart.COMMENTS: "nothing" if self.ticket.comment_count else "all",
            JiraTicketPart.HISTORY: "all" if len(self.ticket.history or []) <= 1 else "some",
        }
        return [self._part(part, shown.get(part, "nothing")) for part in self.asked]

    @property
    def _fixed(self) -> list[str]:
        """The fields, the description and the related tickets."""
        ticket = self.ticket.overview
        cell = {field: field.cell(ticket) for field in _SHOWN_FIELDS}
        files = ", ".join(attachment.filename for attachment in self.ticket.attachments) or "-"
        return [
            f"Title: {ticket.summary}",
            f"Type: {cell[_F.TYPE]}. Status: {cell[_F.STATUS]} ({cell[_F.OPEN_OR_DONE]}). Priority: "
            f"{cell[_F.PRIORITY]}. Resolution: {cell[_F.RESOLUTION]}.",
            f"Reporter: {cell[_F.REPORTER]}. Assignee: {cell[_F.ASSIGNEE]}.",
            f"Created: {cell[_F.CREATED]}. Updated: {cell[_F.UPDATED]}. Resolved: {cell[_F.RESOLVED]}. Due: "
            f"{cell[_F.DUE]}. Times are in the time zone {self.time_zone}.",
            f"Fix versions: {cell[_F.FIX_VERSION]}. Labels: {cell[_F.LABEL]}. Components: {cell[_F.COMPONENT]}.",
            *(f"{field.words[:1].upper()}{field.words[1:]}: {field.shown(ticket)}" for field in self.extra),
            f"Attached files: {files}.",
            "Description:",
            self.ticket.description or "(empty)",
            *self._related,
        ]

    @property
    def _related(self) -> list[str]:
        if self.ticket.related is None:
            return []
        children = self.ticket.epic_tickets or []
        rows = [self._related_line(related) for related in [*self.ticket.related, *children]]
        return ["Related tickets:", *(self._epic_lines(children) if self.ticket.is_epic else []), *(rows or ["(none)"])]

    def _epic_lines(self, children: Sequence[JiraRelatedTicket]) -> list[str]:
        done = f" Of these: {JiraDoneCount.of([child.status for child in children]).text}." if children else ""
        return [f"Tickets of this epic: {len(children)}.{done}"]

    @staticmethod
    def _related_line(related: JiraRelatedTicket) -> str:
        status = related.status
        state = f"{status.name} ({_SIDES[status.done]})" if status else "- (unknown)"
        away = "" if related.in_permitted_project else " | cannot be opened here"
        title = " ".join(related.summary.split())
        return f"- {related.relation}: {related.key} | {title} | {related.issue_type or '-'} | {state}{away}"

    @property
    def _listed(self) -> list[tuple[JiraTicketPart, str, list[list[str]]]]:
        """Comments, then changes: each with its title and its entries, newest first."""
        listed = []
        if self.ticket.comments is not None:
            comments = [
                [f"- {comment.created:%Y-%m-%d %H:%M} {self._name(comment.author)}: {comment.text}"]
                for comment in self.ticket.comments
            ]
            listed.append((JiraTicketPart.COMMENTS, "Comments, newest first:", comments))
        if self.ticket.history is not None:
            changes = [self._change_lines(entry) for entry in self.ticket.history]
            title = f"Change history, newest first (times in the time zone {self.time_zone}):"
            listed.append((JiraTicketPart.HISTORY, title, changes))
        return listed

    @classmethod
    def _change_lines(cls, entry: JiraHistoryEntry) -> list[str]:
        who = f"{entry.created:%Y-%m-%d %H:%M} {cls._name(entry.author)}"
        return [f"- {who}: {' '.join(change.text.split())}" for change in entry.changes]

    @staticmethod
    def _name(person: JiraPerson | None) -> str:
        return (person.name if person else None) or JiraPersonLabels.NAMELESS

    def _fitting(self, entries: list[list[str]], size: int, most: int) -> tuple[list[list[str]], int]:
        kept = []
        for entry in entries:
            needed = len(self.counter("\n".join(entry))) + 1
            if size + needed > most:
                break
            kept.append(entry)
            size += needed
        return kept, size

    def _left_out(self, part: JiraTicketPart, kept: int, total: int) -> list[str]:
        """What is missing and why; nothing when the latest change above is the only one."""
        hidden = total - kept
        lines = []
        if part is JiraTicketPart.HISTORY and self.latest_change_above and not kept:
            more = f"{total - 1} more {'is' if total == 2 else 'are'} not shown."
            lines += [f"(Its latest change is in the list above; {more})"] if total > 1 else []
        elif hidden:
            what = "comments" if part is JiraTicketPart.COMMENTS else "changes"
            lines.append(f"({hidden} older {what} are not shown for lack of room.)")
        if part is JiraTicketPart.COMMENTS and total < self.ticket.comment_count:
            lines.append(f"({total} of {self.ticket.comment_count} comments could be loaded.)")
        return lines

    def _how_much(self, part: JiraTicketPart, kept: int, total: int) -> str:
        if part is JiraTicketPart.HISTORY and self.latest_change_above:
            return "all" if kept == total or total <= 1 else "some"
        complete = kept == total and (part is not JiraTicketPart.COMMENTS or total >= self.ticket.comment_count)
        if complete:
            return "all"
        return "some" if kept else "nothing"

    @property
    def _not_loaded(self) -> list[str]:
        """The history and the tickets of an epic have no number: Jira gives none without another request."""
        ticket = self.ticket
        missing = []
        if ticket.comments is None and ticket.comment_count:
            missing.append(self._counted(ticket.comment_count, "comment", "comments"))
        if ticket.related is None:
            missing += self._related_there_are
        listed = [text for text in (", ".join(missing), "history" if ticket.history is None else "") if text]
        return [f"Not loaded: {'; '.join(listed)}. Call read_tickets with include to load them."] if listed else []

    @property
    def _related_there_are(self) -> list[str]:
        ticket = self.ticket
        there_are = []
        if ticket.link_count:
            there_are.append(self._counted(ticket.link_count, "linked ticket", "linked tickets"))
        if ticket.subtask_count:
            there_are.append(self._counted(ticket.subtask_count, "sub-task", "sub-tasks"))
        there_are += ["parent"] if ticket.has_parent else []
        there_are += ["tickets of this epic"] if ticket.is_epic else []
        return there_are

    @staticmethod
    def _counted(number: int, one: str, several: str) -> str:
        return f"{number} {one if number == 1 else several}"

    def _cut(self, room: int) -> list[str]:
        text = "\n".join(self._fixed)
        kept = max(int(len(text) * (room - self.CUT_MARGIN) / len(self.counter(text))), 0)
        return [f"{text[:kept]}\n[…]", "(This ticket was shortened: it is too long to show whole.)"]

    def _size_of(self, lines: Sequence[str]) -> int:
        return len(self.counter("\n".join(lines))) + self.TAG_TOKENS

    def _part(self, part: str, shown: str) -> JiraShownPart:
        return JiraShownPart(key=self.ticket.key, part=part, shown=shown)


_SHOWN_FIELDS = [
    _F.TYPE,
    _F.STATUS,
    _F.OPEN_OR_DONE,
    _F.PRIORITY,
    _F.RESOLUTION,
    _F.REPORTER,
    _F.ASSIGNEE,
    _F.CREATED,
    _F.UPDATED,
    _F.RESOLVED,
    _F.DUE,
    _F.FIX_VERSION,
    _F.LABEL,
    _F.COMPONENT,
]
