from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.jira_selected_group import JiraSelectedGroup
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_field import JiraSprintField


class JiraSelectedTickets(BaseModel):
    """What a call selected, with everything that must stand above its result."""

    model_config = ConfigDict(frozen=True)

    condition: Annotated[str, Field(description="The whole condition beside the arguments, typed JQL included.")]
    head: Annotated[list[str], Field(description="The condition, the projects, and what else to know, line by line.")]
    groups: Annotated[list[JiraSelectedGroup], Field(description="One, or one for each person of that name.")]
    known: Annotated[JiraKnownValues, Field(description="The values Jira has.")]
    record: Annotated[JiraCallRecord, Field(description="For the end of the turn.")]
    sprints: Annotated[
        JiraSprintField | None, Field(description="The sprints the condition asks for; None if it asks for none.")
    ] = None

    def lines_of(self, group: Annotated[JiraSelectedGroup, "One of the groups"]) -> list[str]:
        """Its title, needed only when there are several."""
        return [f"== {', '.join(group.people)}"] if len(self.groups) > 1 else []
