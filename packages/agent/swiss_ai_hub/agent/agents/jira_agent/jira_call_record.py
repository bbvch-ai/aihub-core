from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart


class JiraCallRecord(BaseModel):
    """What one tool call leaves for the end of the turn, where code decides between an answer and a refusal and tells
    the user what the model may not say."""

    model_config = ConfigDict(frozen=True)

    found: Annotated[
        bool, Field(description="Whether it showed something to answer from: tickets, or the dates of a release.")
    ] = False
    failure: Annotated[RefusalReason | None, Field(description="Why it gave nothing at all.")] = None
    sentence: Annotated[
        str, Field(description="What the user reads if the turn ends for this failure; empty for the general text.")
    ] = ""
    notes: Annotated[list[JiraQueryNote], Field(description="How the query read the request.")] = []
    told: Annotated[list[str], Field(description="What the user must know, typed JQL as its name.")] = []
    typed: Annotated[str | None, Field(description="The name of the typed condition it ran, e.g. JQL-1.")] = None
    in_comments: Annotated[bool, Field(description="Whether Jira matched words in comments.")] = False
    counted_in_groups: Annotated[bool, Field(description="Whether it gave numbers per value.")] = False
    parts: Annotated[list[JiraShownPart], Field(description="What it showed of the tickets it was asked to read.")] = []
