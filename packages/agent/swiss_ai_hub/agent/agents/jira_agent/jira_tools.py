from typing import Annotated, Any, Literal, get_args, override

from llama_index.core.tools import FunctionTool
from llama_index.core.tools.tool_spec.base import BaseToolSpec
from pydantic import Field, create_model

from swiss_ai_hub.agent.agents.jira_agent.jira_count_request import JiraCountRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_read_request import JiraReadRequest
from swiss_ai_hub.agent.agents.jira_agent.jira_selection_arguments import JiraSelectionArguments
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_counter import JiraTicketCounter
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_finder import JiraTicketFinder
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_reader import JiraTicketReader
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_call import JiraToolCall
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_result import JiraToolResult
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

Group = Literal[
    "project",
    "type",
    "status",
    "open_or_done",
    "priority",
    "resolution",
    "label",
    "component",
    "fix_version",
    "epic",
    "assignee",
    "reporter",
    "changed_by",
    "month_created",
    "month_resolved",
    "sprint",
]
Column = Literal[
    "priority",
    "resolution",
    "assignee",
    "reporter",
    "labels",
    "components",
    "fix_versions",
    "parent",
    "created",
    "updated",
    "resolved",
    "due",
    "sprint",
    "story_points",
]
Sort = Literal["created", "updated", "resolved", "due", "rank"]
Place = Literal["title", "description", "title_or_description", "comments"]
Part = Literal["comments", "related", "history"]

_REQUEST = (
    "Which tickets, in plain words: project, version, type, status, open or done, priority, label, component, parent, "
    "sprint, dates. People, past changes and words to look for have arguments of their own."
)
_TYPED_JQL = (
    "Only for a name such as [JQL-1] in the user's message: that name. It runs as typed; request can narrow it or stay "
    "empty. One per call."
)
_COLUMNS = "Fields to show besides key, title, type and status."
_TERMS = (
    "Words or phrases to look for, in their basic form and in each language the tickets may use. Tickets with one of "
    "them and with none are given apart."
)
_TERMS_IN = "Title for a topic. Comments are searched by Jira itself, approximately."
_ASSIGNEE = "Name, or part of it, of who the tickets are assigned to."
_REPORTER = "Name, or part of it, of who created them."
_CHANGED_BY = "Name, or part of it, of who made the change, e.g. closed them. Needs change."
_CHANGE = (
    "A past change: field or field=new value, e.g. open_or_done=done for closed, open_or_done=open for reopened, "
    "status=In Progress, assignee, any."
)
_CHANGE_SINCE = "First day of the change, YYYY-MM-DD."
_CHANGE_UNTIL = "Last day of the change, YYYY-MM-DD."
_SORT_BY = "A date, or rank for the order of the backlog."
_OLDEST_FIRST = "The earliest date first, not the latest."
_PAGE = "From 1."
_GROUP_BY = (
    "Up to two fields to give the numbers per value of, e.g. ['type', 'status']. ['epic'] and ['sprint'] also give "
    "done and not done."
)
_SHARE_OF = (
    "For every percentage: the part as field=value, e.g. 'type=Bug'. request selects the WHOLE, never only the part. "
    "With one group_by field the share within each value."
)
_SUM_OF = (
    "A number field to add up instead of counting tickets: story_points, or an additional field. Gives what is done "
    "and not done of it. Works with one group_by field, and with share_of."
)
_LEAVE_OUT = (
    "Values of group_by to leave out, e.g. import labels; 'gh-x-*' for all that start so. Their tickets still count."
)
_KEYS = "Ticket keys, e.g. ['ABC-12'], at most 20; with history the latest change of up to 100."
_INCLUDE = (
    "What to load besides fields and description: comments; related for parent, sub-tasks, links and the tickets of "
    "an epic; history for who changed what and when."
)
_PICTURE_QUESTION = "What to find out from pictures, as a complete question. Only if needed."

_LABELS = "agent.jira_agent.tools"
_NAMES = {"group_by": Group, "columns": Column}


class JiraTools(BaseToolSpec):
    """The three read-only tools of the step-by-step mode. A model sees the texts here as they are; they were measured
    in a trial, so a change of wording needs another measurement. The work is done by the classes they call."""

    spec_functions = ["find_tickets", "count_tickets", "read_tickets"]

    def __init__(self, context: ToolContext) -> None:
        self._call = JiraToolCall(context)

    @override
    def to_tool_list(self, *args: Any, **kwargs: Any) -> list[FunctionTool]:
        """The administrator's fields stand among the names a tool lists, where a model looks for them. Sprint and story
        points are there already, or are no value of the argument. A name every Jira has too would mean Jira's own
        field; for the administrator's the prompt gives the id."""
        tools = super().to_tool_list(*args, **kwargs)
        named = self._call.config.additional_field_names()
        names = [name for name in named if not (JiraExtraFields.is_always_known(name) or JiraFieldName.is_taken(name))]
        for tool in tools if names else []:
            schema = tool.metadata.fn_schema
            listed = {name: field for name, field in schema.model_fields.items() if name in ("group_by", "columns")}
            tool.metadata.fn_schema = create_model(
                schema.__name__,
                __base__=schema,
                **{
                    name: (
                        list[Literal[(*get_args(_NAMES[name]), *names)]] | None,
                        Field(None, description=field.description),
                    )
                    for name, field in listed.items()
                },
            )
        return tools

    @ToolOptions.of(label=AgentLocaleString.from_i18n_path(f"{_LABELS}.find_tickets"))
    async def find_tickets(
        self,
        request: Annotated[str | None, _REQUEST] = None,
        typed_jql: Annotated[str | None, _TYPED_JQL] = None,
        columns: Annotated[list[Column] | None, _COLUMNS] = None,
        terms: Annotated[list[str] | None, _TERMS] = None,
        terms_in: Annotated[Place, _TERMS_IN] = "title_or_description",
        assignee: Annotated[str | None, _ASSIGNEE] = None,
        reporter: Annotated[str | None, _REPORTER] = None,
        changed_by: Annotated[str | None, _CHANGED_BY] = None,
        change: Annotated[str | None, _CHANGE] = None,
        change_since: Annotated[str | None, _CHANGE_SINCE] = None,
        change_until: Annotated[str | None, _CHANGE_UNTIL] = None,
        sort_by: Annotated[Sort | None, _SORT_BY] = None,
        oldest_first: Annotated[bool, _OLDEST_FIRST] = False,
        page: Annotated[int, _PAGE] = 1,
    ) -> str:
        """Lists tickets, one row each, to see which there are or what they are about."""

        self._call.selects = True

        async def find() -> JiraToolResult:
            arguments = JiraSelectionArguments.of(
                request=request,
                typed_jql=typed_jql,
                terms=terms,
                terms_in=terms_in,
                assignee=assignee,
                reporter=reporter,
                changed_by=changed_by,
                change=change,
                change_since=change_since,
                change_until=change_until,
            )
            self._call.asked = repr(("find", arguments, columns, sort_by, oldest_first, page))
            return await JiraTicketFinder.find(self._call, arguments, columns, sort_by, oldest_first, page)

        return await self._call.run(find)

    @ToolOptions.of(label=AgentLocaleString.from_i18n_path(f"{_LABELS}.count_tickets"))
    async def count_tickets(
        self,
        request: Annotated[str | None, _REQUEST] = None,
        typed_jql: Annotated[str | None, _TYPED_JQL] = None,
        group_by: Annotated[list[Group] | None, _GROUP_BY] = None,
        share_of: Annotated[str | None, _SHARE_OF] = None,
        sum_of: Annotated[str | None, _SUM_OF] = None,
        terms: Annotated[list[str] | None, _TERMS] = None,
        terms_in: Annotated[Place, _TERMS_IN] = "title_or_description",
        assignee: Annotated[str | None, _ASSIGNEE] = None,
        reporter: Annotated[str | None, _REPORTER] = None,
        changed_by: Annotated[str | None, _CHANGED_BY] = None,
        change: Annotated[str | None, _CHANGE] = None,
        change_since: Annotated[str | None, _CHANGE_SINCE] = None,
        change_until: Annotated[str | None, _CHANGE_UNTIL] = None,
        leave_out: Annotated[list[str] | None, _LEAVE_OUT] = None,
    ) -> str:
        """Counts tickets exactly, with the highest, the lowest and the differences. To compare versions, projects or
        people, select all of them in one call and group by that field."""

        self._call.selects = True

        async def count() -> JiraToolResult:
            extra = await self._call.extra_fields()
            arguments = JiraSelectionArguments.of(
                request=request,
                typed_jql=typed_jql,
                terms=terms,
                terms_in=terms_in,
                assignee=assignee,
                reporter=reporter,
                changed_by=changed_by,
                change=change,
                change_since=change_since,
                change_until=change_until,
                grouped_by_person=JiraCountRequest.from_arguments(group_by, share_of, extra=extra).asks_who_changed,
            )
            words_in = arguments.place if arguments.terms else None
            counted = JiraCountRequest.from_arguments(group_by, share_of, leave_out, words_in, sum_of, extra)
            self._call.asked = repr(("count", arguments, counted))
            return await JiraTicketCounter.count(self._call, arguments, counted)

        return await self._call.run(count)

    @ToolOptions.of(label=AgentLocaleString.from_i18n_path(f"{_LABELS}.read_tickets"))
    async def read_tickets(
        self,
        keys: Annotated[list[str], _KEYS],
        include: Annotated[list[Part] | None, _INCLUDE] = None,
        picture_question: Annotated[str | None, _PICTURE_QUESTION] = None,
    ) -> str:
        """Reads whole tickets. Include comments when the question is about reasons, decisions, causes or workarounds:
        they are often only there."""

        async def read() -> JiraToolResult:
            request = JiraReadRequest.of(keys, include)
            self._call.asked = repr(("read", request, picture_question))
            return await JiraTicketReader(self._call, request, picture_question).read()

        return await self._call.run(read)
