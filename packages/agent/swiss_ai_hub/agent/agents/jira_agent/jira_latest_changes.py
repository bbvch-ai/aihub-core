from collections.abc import Sequence
from typing import Annotated

from swiss_ai_hub.core.jira import JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_changed_tickets import JiraChangedTickets


class JiraLatestChanges:
    """The latest change of every ticket asked for, one line each, also of those there is no room to show."""

    @staticmethod
    def lines(
        tickets: Annotated[Sequence[JiraTicketOverview], "Tickets with their whole history"],
        time_zone: Annotated[str, "The zone every time is in"],
    ) -> list[str]:
        changed = sorted(
            (ticket for ticket in tickets if ticket.history), key=lambda ticket: ticket.history[0].created, reverse=True
        )
        never = [ticket.key for ticket in tickets if not ticket.history]
        return [
            f"Latest change of every ticket listed here, newest first (times in the time zone {time_zone}):",
            *(f"- {ticket.key}: {JiraChangedTickets.latest(ticket)}" for ticket in changed),
            *([f"Never changed since they were created: {', '.join(never)}."] if never else []),
        ]
