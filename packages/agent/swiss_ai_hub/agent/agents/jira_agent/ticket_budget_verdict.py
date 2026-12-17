from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.agents.jira_agent.ticket_budget_outcome import TicketBudgetOutcome


class TicketBudgetVerdict(BaseModel):
    """What the budget check found, with the numbers a refusal names so the user knows how far to narrow."""

    outcome: Annotated[TicketBudgetOutcome, Field(description="Whether the tickets fit, and why not.")]
    room: Annotated[int, Field(description="Tokens the whole prompt may take.")]
    cost: Annotated[int, Field(description="Tokens the prompt takes with every ticket and no history.")] = 0
    largest: Annotated[
        list[str], Field(description="Keys of the largest tickets, largest first: what to leave out.")
    ] = []
    largest_cost: Annotated[int, Field(description="Tokens the largest ticket takes alone.")] = 0
