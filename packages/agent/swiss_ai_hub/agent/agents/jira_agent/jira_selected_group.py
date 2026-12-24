from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets


class JiraSelectedGroup(BaseModel):
    """The tickets of a selection, or of one of several people with the name asked for."""

    model_config = ConfigDict(frozen=True)

    people: Annotated[list[str], Field(description="Whose tickets, e.g. assignee Jan Bär; empty without a name.")]
    selected: Annotated[
        list[JiraTicketOverview] | JiraChangedTickets, Field(description="The tickets, or those with the change.")
    ]

    @property
    def number(self) -> int:
        return len(self.selected.tickets if isinstance(self.selected, JiraChangedTickets) else self.selected)

    @property
    def nobody_matched(self) -> bool:
        return isinstance(self.selected, JiraChangedTickets) and self.selected.nobody_matched

    @property
    def looked_at_any(self) -> bool:
        changed = isinstance(self.selected, JiraChangedTickets)
        return bool(self.number or (changed and self.selected.looked_at))
