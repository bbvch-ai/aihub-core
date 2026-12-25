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

_FIND_REQUEST = (
    "Which tickets, in plain words, by their fields: project, version, type, status, open or done, priority, "
    "label, component, parent, sprint, dates. Complete in itself. No person (use assignee, reporter or changed_by), no "
    "past change (use change) and no words to look for in the text (use terms)."
)
_COUNT_REQUEST = (
    "Which tickets to count over, in plain words, by their fields: project, version, type, status, open or done, "
    "priority, label, component, parent, sprint, dates. Complete in itself. No person (use assignee, reporter or "
    "changed_by), no past change (use change), no words to look for in the text (use terms) and no values to "
    "leave out (use leave_out)."
)
_TYPED_JQL = (
    "Only when the user's message holds [JQL-1] or the like: that name, e.g. JQL-1. The user's own condition then"
    " runs exactly as typed. One per call: two conditions are two calls. request may then stay empty; it can only"
    " narrow the selection."
)
_COLUMNS = "Fields to show besides key, title, type and status. Only those the question needs."
_FIND_TERMS = (
    "Words or phrases to look for in the tickets, whole words in their singular or basic form, in each language "
    "the tickets may use. The tickets with at least one of them and those with none are listed apart."
)
_COUNT_TERMS = (
    "Words or phrases to count the tickets that mention them, one number per term. Whole words in their singular "
    "or basic form, in each language the tickets may use."
)
_TERMS_IN = (
    "Where terms are looked for. Use title for the topic or product area of a ticket. In comments Jira itself "
    "searches, and the number is approximate."
)
_ASSIGNEE = (
    "The name, or a part of it, of the person the tickets are assigned to; not who closed or changed them, use "
    "changed_by."
)
_REPORTER = (
    "The name, or a part of it, of the person who reported (created) the tickets; not who closed or changed them,"
    " use changed_by."
)
_CHANGED_BY = "The name, or a part of it, of the person who changed the tickets, e.g. who closed them. Needs change."
_CHANGE = (
    "Select by a past change: a field, or field=new value. open_or_done=done for closed, open_or_done=open for "
    "reopened, status=In Progress, assignee, any."
)
_CHANGE_SINCE = "First day of the change, YYYY-MM-DD. Needs change."
_CHANGE_UNTIL = "Last day of the change, YYYY-MM-DD. Needs change."
_SORT_BY = (
    "The date to sort by, e.g. created for the oldest or newest tickets. rank for the order of the backlog, "
    "highest first."
)
_OLDEST_FIRST = "True for the earliest date first; otherwise the latest comes first."
_PAGE = "The page to show, from 1."
_GROUP_BY = (
    "Up to two fields to give the numbers per value of, e.g. ['type', 'status'] for a table of types by status. "
    "['epic'] gives the done and not done of each epic."
)
_SHARE_OF = (
    "For every share or percentage: the field and value whose share is wanted, as field=value, e.g. 'type=Bug'. "
    "With one group_by field it is worked out within each of its values, e.g. the share of bugs of each "
    "fix_version. Select ALL tickets of the whole, never only the ones with that value."
)
_SUM_OF = (
    "A number field to add up instead of counting tickets: story_points, or an additional field. With one group_by "
    "field per value of it; with share_of the share of the sum."
)
_LEAVE_OUT = (
    "Values of the group_by fields to leave out, e.g. import labels. A trailing * matches every value that starts"
    " so, e.g. 'gh-x-*'. The tickets themselves stay counted."
)
_KEYS = "Ticket keys, e.g. ['ABC-12'], at most 20. With history in include, the latest change is shown for up to 100."
_INCLUDE = (
    "What to load besides the fields and the description: comments; related for parent, sub-tasks, linked tickets"
    " and the tickets of an epic, with their status; history for who changed what and when."
)
_PICTURE_QUESTION = (
    "What to find out from the pictures shown in the tickets, as a complete question. Only when the question "
    "needs a picture."
)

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
        request: Annotated[str | None, _FIND_REQUEST] = None,
        typed_jql: Annotated[str | None, _TYPED_JQL] = None,
        columns: Annotated[list[Column] | None, _COLUMNS] = None,
        terms: Annotated[list[str] | None, _FIND_TERMS] = None,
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
        """Lists tickets, one row each: key, title, type, status, and the columns asked for. Use it to see which tickets
        there are or what they are about. Never count the rows: use count_tickets for every number."""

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
        request: Annotated[str | None, _COUNT_REQUEST] = None,
        typed_jql: Annotated[str | None, _TYPED_JQL] = None,
        group_by: Annotated[list[Group] | None, _GROUP_BY] = None,
        share_of: Annotated[str | None, _SHARE_OF] = None,
        sum_of: Annotated[str | None, _SUM_OF] = None,
        terms: Annotated[list[str] | None, _COUNT_TERMS] = None,
        terms_in: Annotated[Place, _TERMS_IN] = "title_or_description",
        assignee: Annotated[str | None, _ASSIGNEE] = None,
        reporter: Annotated[str | None, _REPORTER] = None,
        changed_by: Annotated[str | None, _CHANGED_BY] = None,
        change: Annotated[str | None, _CHANGE] = None,
        change_since: Annotated[str | None, _CHANGE_SINCE] = None,
        change_until: Annotated[str | None, _CHANGE_UNTIL] = None,
        leave_out: Annotated[list[str] | None, _LEAVE_OUT] = None,
    ) -> str:
        """Counts tickets exactly, in total, per value of up to two fields, or per term they mention, with the highest,
        the lowest and the differences. Use it for every number, share, ranking or comparison in an answer. For a
        share or percentage give share_of. To compare versions, projects or people, select all of them in one call and
        group by fix_version, project, assignee or reporter."""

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
        """Reads whole tickets: their fields and description, and what include names. The result says what was not
        loaded. Include comments when the question is about reasons, decisions, causes or workarounds: they are often
        only there."""

        async def read() -> JiraToolResult:
            request = JiraReadRequest.of(keys, include)
            self._call.asked = repr(("read", request, picture_question))
            return await JiraTicketReader(self._call, request, picture_question).read()

        return await self._call.run(read)
