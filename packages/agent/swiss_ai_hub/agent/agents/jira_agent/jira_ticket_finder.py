from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.jira import JiraTicketField

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_list import JiraTicketList
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_result import JiraToolResult
from swiss_ai_hub.agent.capabilities.record_extraction.table_reading_budget import TableReadingBudget


class JiraTicketFinder:
    """The work of `find_tickets`: a page of tickets, one row each."""

    @classmethod
    async def find(
        cls,
        call: Annotated[JiraToolCall, "What the call may use"],
        arguments: Annotated[JiraSelectionArguments, "Which tickets"],
        columns: Annotated[Sequence[str] | str | None, "As the model gave them"],
        sort_by: Annotated[str | None, "As the model gave it"],
        oldest_first: Annotated[bool, "The earliest date first"],
        page: Annotated[int | None, "From 1"],
    ) -> JiraToolResult:
        sort = JiraFieldName.sorting(sort_by)
        number = cls._page(page)
        question, extra, profile = await call.question(), await call.extra_fields(), await call.profile()
        shown = cls._columns(JiraFieldName.columns(columns, extra), sort, arguments)
        async with call.session() as session:
            selected = await JiraTicketSelection(call, session, question, arguments, extra, profile).tickets(
                cls._fields(shown, arguments),
                ranked=sort is JiraFieldName.RANK,
                extra=[column for column in shown if isinstance(column, JiraExtraField)],
            )
            time_zone = session.time_zone.key
        lines = list(selected.head)
        for group in selected.groups:
            tickets = JiraTicketList(
                selected=group.selected,
                condition=selected.condition,
                profile=profile,
                columns=shown,
                sort=sort,
                oldest_first=bool(oldest_first),
                page=number,
                terms=arguments.terms,
                place=arguments.place,
                time_zone=time_zone,
                room=TableReadingBudget.page_tokens(call.config) // len(selected.groups),
                counter=TableReadingBudget.counter(call.config),
                sprints=selected.sprints,
            )
            lines += [*selected.lines_of(group), *tickets.lines]
        return JiraToolResult(text="\n".join(lines), record=selected.record)

    @staticmethod
    def _page(asked: int | str | None) -> int:
        """A model may write it as text; the loop does not check that it is a number."""
        written = str(asked or 1).strip()
        if not written.isdecimal() or int(written) < 1:
            raise JiraCallRefusedError(f"page is a number from 1, not {written}. Nothing was read.")
        return int(written)

    @staticmethod
    def _columns(
        asked: list[JiraFieldName | JiraExtraField], sort: JiraFieldName | None, arguments: JiraSelectionArguments
    ) -> list[JiraFieldName | JiraExtraField]:
        """The date sorted by and the person asked for are always shown, so the answer can be checked."""
        date = [sort] if sort is not None and sort is not JiraFieldName.RANK else []
        people = [
            field
            for field, name in (
                (JiraFieldName.ASSIGNEE, arguments.assignee),
                (JiraFieldName.REPORTER, arguments.reporter),
            )
            if name
        ]
        return list(dict.fromkeys([*asked, *date, *people]))

    @staticmethod
    def _fields(
        columns: Sequence[JiraFieldName | JiraExtraField], arguments: JiraSelectionArguments
    ) -> list[JiraTicketField]:
        always = [JiraTicketField.SUMMARY, JiraTicketField.ISSUE_TYPE, JiraTicketField.STATUS]
        words = arguments.place.ticket_fields if arguments.terms else []
        shown = [column.ticket_field for column in columns if column.ticket_field]
        return list(dict.fromkeys([*always, *shown, *words]))
