from typing import Annotated

from pydantic import Field
from swiss_ai_hub.core.events.agent import ControlEvent

from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource


class JiraQueryWrittenEvent(ControlEvent):
    """The condition Jira accepted for this turn, alone and combined with the projects and the fixed filter.

    It carries the condition only. The tickets are read again where they are answered, so they never travel on an
    event, and the fixed filter stays in the profile.
    """

    condition: Annotated[str, Field(description="The JQL condition; empty selects every ticket in scope.")]
    source: Annotated[JqlSource, Field(description="Whether the user wrote the condition or the model did.")]
    attempts: Annotated[int, Field(ge=1, description="How many readings it took to write a condition Jira accepts.")]
