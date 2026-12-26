from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_done_count import JiraDoneCount
from swiss_ai_hub.agent.agents.jira_agent.jira_person_labels import JiraPersonLabels


class JiraChangedTickets(BaseModel):
    """The tickets with the change asked for, made by one person or by anybody. Tickets are counted, not changes."""

    model_config = ConfigDict(frozen=True)

    tickets: Annotated[
        list[JiraTicketOverview], Field(description="Their history holds only the changes that fit, newest first.")
    ]
    person: Annotated[str | None, Field(description="Who made them, the full name as in Jira.")] = None
    looked_at: Annotated[
        int | None,
        Field(
            description="Of how many tickets; None with a period, as tickets without a recent update are not loaded."
        ),
    ] = None
    nobody_matched: Annotated[
        bool, Field(description="Whether a name was given and nobody of that name made such a change.")
    ] = False
    remarks: Annotated[list[str], Field(description="What else to know about the number.")] = []

    @property
    def summary(self) -> str:
        """How many tickets, by whom, and how they stand today, since one changed back still counts."""
        if self.nobody_matched:
            return f"Total: 0 tickets. {' '.join(self.remarks)}"
        number = len(self.tickets)
        tickets = "ticket has" if number == 1 else "tickets have"
        found = f"{number} {tickets}" if self.looked_at is None else f"{number} of {self.looked_at} tickets have"
        by = f", made by {self.person}" if self.person else ""
        today = [f"Today: {JiraDoneCount.of(self.tickets).text}."] if number else []
        return " ".join([f"Total: {found} such a change{by}.", *today, *self.remarks])

    @staticmethod
    def latest(ticket: Annotated[JiraTicketOverview, "One of the tickets"]) -> str:
        """`2026-08-01 10:15 Anna Meier: status: To Do → Done`, on one line."""
        entry = ticket.history[0]
        author = (entry.author.name if entry.author else None) or JiraPersonLabels.NAMELESS
        changes = "; ".join(change.text for change in entry.changes)
        return " ".join(f"{entry.created:%Y-%m-%d %H:%M} {author}: {changes}".split())
