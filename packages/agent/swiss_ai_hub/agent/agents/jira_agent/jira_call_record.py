from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraSide
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart


class JiraCallRecord(BaseModel):
    """What one tool call leaves for the end of the turn, where code decides between an answer and a refusal and tells
    the user what the model may not say."""

    model_config = ConfigDict(frozen=True)

    asked: Annotated[
        str, Field(description="The arguments as the call read them, which tell the same call made again.")
    ] = ""
    selects: Annotated[bool, Field(description="Whether it was a call to find or count tickets.")] = False
    found: Annotated[
        bool, Field(description="Whether it showed something to answer from: tickets, or the dates of a release.")
    ] = False
    failure: Annotated[RefusalReason | None, Field(description="Why it gave nothing at all.")] = None
    sentence: Annotated[
        str, Field(description="What the user reads if the turn ends for this failure; empty for the general text.")
    ] = ""
    always_said: Annotated[
        bool,
        Field(
            description="Whether the sentence also follows an answer of the model. Not for what this assistant's own "
            "code refused or did not find: the model read why, and says it better than a fixed sentence."
        ),
    ] = False
    notes: Annotated[list[JiraQueryNote], Field(description="How the query read the request.")] = []
    told: Annotated[list[str], Field(description="What the user must know, in their language.")] = []
    names: Annotated[list[JiraNameSearch], Field(description="Every name it looked for of who made a change.")] = []
    unseen: Annotated[
        JiraSide | None, Field(description="The side it was asked for and the profile hides, e.g. open tickets.")
    ] = None
    typed: Annotated[str | None, Field(description="The name of the typed condition it ran, e.g. JQL-1.")] = None
    in_comments: Annotated[bool, Field(description="Whether Jira matched words in comments.")] = False
    counted_in_groups: Annotated[bool, Field(description="Whether it gave numbers per value.")] = False
    parts: Annotated[list[JiraShownPart], Field(description="What it showed of the tickets it was asked to read.")] = []
