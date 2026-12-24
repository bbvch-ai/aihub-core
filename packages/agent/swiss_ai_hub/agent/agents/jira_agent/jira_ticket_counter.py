from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_count import JiraTicketCount
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_selection import JiraTicketSelection
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_result import JiraToolResult


class JiraTicketCounter:
    """The work of `count_tickets`: numbers only, never a single ticket."""

    @classmethod
    async def count(
        cls,
        call: Annotated[JiraToolCall, "What the call may use"],
        arguments: Annotated[JiraSelectionArguments, "Which tickets"],
        request: Annotated[JiraCountRequest, "The groups or the share"],
    ) -> JiraToolResult:
        profile = await call.profile()
        request.refuse_what_the_profile_settles(profile)
        cls._refuse_epics_without_a_parent(call, request)
        fields = [*request.ticket_fields, *(arguments.place.ticket_fields if arguments.terms else [])]
        question, extra = await call.question(), await call.extra_fields()
        async with call.session() as session:
            selected = await JiraTicketSelection(call, session, question, arguments, extra, profile).tickets(
                fields, request, extra=request.extra_fields
            )
        lines = list(selected.head)
        for group in selected.groups:
            count = JiraTicketCount(
                selected=group.selected,
                condition=selected.condition,
                profile=profile,
                request=request.narrowed_to(selected.sprints),
                terms=arguments.terms,
                place=arguments.place,
                known=selected.known,
                sprints=selected.sprints,
            )
            lines += [*selected.lines_of(group), *count.lines]
        return JiraToolResult(text="\n".join(lines), record=selected.record)

    @staticmethod
    def _refuse_epics_without_a_parent(call: JiraToolCall, request: JiraCountRequest) -> None:
        if JiraFieldName.EPIC in request.fields and call.config.jira.deployment != "cloud":
            raise JiraCallRefusedError(
                "Nothing was counted: this Jira (Data Center) does not give a ticket's epic, so tickets cannot be "
                "grouped by epic. The tickets of one epic can be selected by its key in the request. Tell the user so."
            )
