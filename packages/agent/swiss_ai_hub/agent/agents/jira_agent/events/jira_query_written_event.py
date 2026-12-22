from typing import Annotated

from pydantic import Field
from swiss_ai_hub.core.events.agent import ControlEvent

from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource


class JiraQueryWrittenEvent(ControlEvent):
    """The condition Jira accepted for this turn, alone and combined with the projects and the fixed filter, and what
    the answer must say about how it reads the request.

    The tickets are read again where they are answered, so they never travel on an event, and the fixed filter stays
    in the profile. The notes travel here because the corrections that made them happen in this step only.
    """

    condition: Annotated[str, Field(description="The JQL condition; empty selects every ticket in scope.")]
    source: Annotated[JqlSource, Field(description="Whether the user wrote the condition or the model did.")]
    attempts: Annotated[int, Field(ge=1, description="How many readings it took to write a condition Jira accepts.")]
    notes: Annotated[
        list[JiraQueryNote],
        Field(description="Values the user named that the query dropped, narrowed, replaced or read as a project."),
    ] = []
