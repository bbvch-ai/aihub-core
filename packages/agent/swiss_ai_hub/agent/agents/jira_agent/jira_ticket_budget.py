from collections.abc import Callable
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.generative_ai import estimate_prompt_tokens, merge_consecutive_messages, usable_input_budget

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_ticket_block import JiraTicketBlock
from swiss_ai_hub.agent.agents.jira_agent.ticket_budget_outcome import TicketBudgetOutcome
from swiss_ai_hub.agent.agents.jira_agent.ticket_budget_verdict import TicketBudgetVerdict
from swiss_ai_hub.agent.capabilities.conversation.conversation_fields import WINDOW_SAFETY_FACTOR


class JiraTicketBudget:
    """Whether every selected ticket fits the answer model's input, measured on the exact prompt it is sent.

    Tickets are never clipped: a selection that does not fit is refused with what to narrow. LiteLLM's
    `max_input_tokens` already excludes the output, so nothing is subtracted for the answer; the safety factor
    absorbs the difference between tiktoken and the served model's tokenizer, as everywhere else.
    """

    LARGEST_NAMED: ClassVar[int] = 3

    @staticmethod
    def prompt_room(config: Annotated[JiraAgentConfig, "The profile"]) -> int:
        """The answer model's window less the safety margin, held to the admin's limit; the limit, or the fallback,
        when no window is known."""
        window = usable_input_budget([config.llm])
        if window is None:
            return config.input_ceiling
        return config.held_to_ceiling(int(window * WINDOW_SAFETY_FACTOR))

    @classmethod
    def verdict(
        cls,
        head: Annotated[list[ChatMessage], "The leading system messages: the client's and the instructions"],
        block: Annotated[JiraTicketBlock, "The selected tickets"],
        question: Annotated[ChatMessage, "The user's message"],
        room: Annotated[int, "Tokens the whole prompt may take"],
        counter: Annotated[Callable[[str], list[int]], "The answer model's token counter"],
    ) -> TicketBudgetVerdict:
        fixed = estimate_prompt_tokens(merge_consecutive_messages([*head, question]), counter)
        if room - fixed <= 0:
            return TicketBudgetVerdict(outcome=TicketBudgetOutcome.MISCONFIGURED, room=room, cost=fixed)
        cost = estimate_prompt_tokens(merge_consecutive_messages([*head, block.message(), question]), counter)
        if cost <= room:
            return TicketBudgetVerdict(outcome=TicketBudgetOutcome.FITS, room=room, cost=cost)
        sizes = sorted(
            ((len(counter(JiraTicketBlock.render(ticket))), ticket.key) for ticket in block.tickets), reverse=True
        )
        largest_cost, largest_key = sizes[0]
        if largest_cost > room - fixed:
            return TicketBudgetVerdict(
                outcome=TicketBudgetOutcome.OVERSIZED_TICKET,
                room=room - fixed,
                cost=cost,
                largest=[largest_key],
                largest_cost=largest_cost,
            )
        return TicketBudgetVerdict(
            outcome=TicketBudgetOutcome.OVER_BUDGET,
            room=room,
            cost=cost,
            largest=[key for _, key in sizes[: cls.LARGEST_NAMED]],
            largest_cost=largest_cost,
        )
