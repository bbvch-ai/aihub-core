from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.jira import JiraSearchSession, JiraTicketDetails, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_latest_changes import JiraLatestChanges
from swiss_ai_hub.agent.agents.jira_agent.jira_picture_reader import JiraPictureReader
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter
from swiss_ai_hub.agent.agents.jira_agent.jira_read_request import JiraReadRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_details_block import JiraTicketDetailsBlock
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_result import JiraToolResult
from swiss_ai_hub.agent.capabilities.record_extraction.table_reading_budget import TableReadingBudget


class JiraTicketReader:
    """The work of `read_tickets`: whole tickets, as far as they fit, and a true sentence on everything that is
    missing."""

    def __init__(
        self,
        call: Annotated[JiraToolCall, "What the call may use"],
        request: Annotated[JiraReadRequest, "Which tickets and parts"],
        picture_question: Annotated[str | None, "What to find out from pictures"] = None,
    ) -> None:
        self._call = call
        self._request = request
        self._picture_question = (picture_question or "").strip()
        self._counter = TableReadingBudget.counter(call.config)
        self._room = TableReadingBudget.page_tokens(call.config)

    async def read(self) -> JiraToolResult:
        """Only the filter goes along, as core adds the projects: a key outside either is answered like one that does
        not exist."""
        clauses = [self._call.config.mandatory_filter]
        fields = await self._call.extra_fields()
        extra = fields.every
        custom = list({field.id: field for asked in extra for field in asked.fields}.values())
        async with self._call.session() as session:
            found = await session.details(self._request.read, clauses, self._request.include, custom)
            others = (
                await session.overviews(
                    clauses, [], limit=len(self._request.latest_only), keys=self._request.latest_only, changes="any"
                )
                if self._request.latest_only
                else []
            )
            time_zone = session.time_zone.key
            tickets = sorted(found, key=self._last_changed, reverse=True)
            latest = self._latest(tickets, others, time_zone)
            blocks, waiting, parts = self._blocks(tickets, latest, time_zone, extra, await self._call.profile())
            pictures = await self._pictures(session, [ticket for ticket in tickets if ticket.key not in waiting])
        came_back = [ticket.key for ticket in [*tickets, *others]]
        parts += self._parts_of_others(others)
        paragraphs = [
            *(["\n".join(latest)] if latest else []),
            *blocks,
            *pictures,
            *([fields.NOT_READ] if fields.failure else []),
            *self._not_found(came_back),
            *([f"Not ticket keys: {', '.join(self._request.not_keys)}."] if self._request.not_keys else []),
            *self._not_read(waiting, [ticket.key for ticket in others], bool(latest)),
        ]
        return JiraToolResult(text="\n\n".join(paragraphs), record=self._record(came_back, parts))

    async def _pictures(self, session: JiraSearchSession, shown: Sequence[JiraTicketDetails]) -> list[str]:
        if not self._picture_question or not shown:
            return []
        return [await JiraPictureReader(self._call, session).look(shown, self._picture_question)]

    @staticmethod
    def _last_changed(ticket: JiraTicketDetails) -> float:
        """What does not fit is then what changed longest ago."""
        updated = ticket.overview.updated
        return updated.timestamp() if updated else 0

    def _latest(
        self, tickets: Sequence[JiraTicketDetails], others: Sequence[JiraTicketOverview], time_zone: str
    ) -> list[str]:
        """Only for several tickets: the history of a single one says it itself."""
        if not self._request.with_history or len(tickets) + len(others) < 2:
            return []
        return JiraLatestChanges.lines([*(ticket.overview for ticket in tickets), *others], time_zone)

    def _blocks(
        self,
        tickets: Sequence[JiraTicketDetails],
        latest: Sequence[str],
        time_zone: str,
        extra: Sequence[JiraExtraField],
        profile: JiraProfileFilter,
    ) -> tuple[list[str], list[str], list[JiraShownPart]]:
        """The tickets that fit, the keys of those that do not, and what was shown of each."""
        room = self._room - (len(self._counter("\n".join(latest))) + 2 if latest else 0)
        blocks, waiting, parts = [], [], []
        for index, ticket in enumerate(tickets):
            block = JiraTicketDetailsBlock(
                ticket=ticket,
                include=self._request.include,
                profile=profile,
                time_zone=time_zone,
                latest_change_above=bool(latest),
                counter=self._counter,
                extra=list(extra),
            )
            if blocks and not block.fits(room):
                waiting.append(ticket.key)
                parts += block.only_latest_change()
                continue
            text, shown = block.shown(room, share=room // (len(tickets) - index))
            blocks.append(text)
            parts += shown
            room -= len(self._counter(text)) + 2
        return blocks, waiting, parts

    def _parts_of_others(self, others: Sequence[JiraTicketOverview]) -> list[JiraShownPart]:
        """Beyond the first 20 only the latest change is shown, and nothing of the rest."""
        asked = [*self._request.include] or [JiraTicketDetailsBlock.DESCRIPTION]
        shown = [
            JiraShownPart(
                key=ticket.key,
                part=part,
                shown="nothing" if part != "history" else "all" if len(ticket.history) <= 1 else "some",
            )
            for ticket in others
            for part in asked
        ]
        unread = [JiraShownPart(key=key, part=part, shown="nothing") for key in self._request.beyond for part in asked]
        return [*shown, *unread]

    def _not_found(self, came_back: Sequence[str]) -> list[str]:
        """The same sentence for a key outside the scope and for one that does not exist. A moved ticket comes back
        under its new key, and Jira does not say which old key was its own."""
        asked = [*self._request.read, *self._request.latest_only]
        missing = [key for key in asked if key not in came_back]
        unasked = [key for key in came_back if key not in asked]
        if missing and unasked:
            return [
                f"Nothing came back under {', '.join(missing)}. {', '.join(unasked)} came back without being asked "
                "for; a moved ticket has a new key."
            ]
        return [f"{key} is not among the tickets this assistant can read." for key in missing]

    def _not_read(self, waiting: Sequence[str], others: Sequence[str], has_latest: bool) -> list[str]:
        lines = []
        latest_only = [*waiting, *others] if has_latest else list(others)
        if latest_only:
            lines.append(
                f"Only the latest change is shown for {', '.join(latest_only)}. Read them in another call only if the "
                "question needs more."
            )
        elif waiting:
            lines.append(
                "NOT read for lack of room, so nothing can be said about them yet: "
                f"{', '.join(waiting)}. Read them in another call if needed."
            )
        if self._request.beyond:
            lines.append(
                f"Not read: {', '.join(self._request.beyond)}. At most {self._request.MOST_TICKETS} tickets per call."
            )
        return lines

    def _record(self, came_back: Sequence[str], parts: list[JiraShownPart]) -> JiraCallRecord:
        if came_back:
            return JiraCallRecord(found=True, parts=parts)
        sentence = self._call.t(
            "agent.jira_agent.messages.unknown_ticket",
            requested=", ".join(self._request.read),
            projects=", ".join(self._call.config.projects()),
        )
        return JiraCallRecord(failure=RefusalReason.UNKNOWN_VALUE, sentence=sentence)
