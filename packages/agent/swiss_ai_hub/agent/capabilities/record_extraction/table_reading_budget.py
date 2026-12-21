from collections.abc import Callable

from llama_index.core.utils import get_tokenizer
from swiss_ai_hub.core.agents import AgentConfig

from swiss_ai_hub.agent.capabilities.conversation.conversation_fields import ConversationFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.context.run.run_context import RunContext

READ_TOKENS_KEY = "record_extraction_read_tokens"
# A page leaves the rest of the loop's cap on one result to the lines around it, which name the rows it covers and
# where to go on; a cut past the cap would take the last rows and those lines with them.
PAGE_SHARE_OF_RESULT = 0.75
# What one answer may read of tables: rows past this would make the loop condense earlier results into summaries,
# and the answer would no longer know which rows it covered.
TURN_SHARE_OF_INPUT = 0.5
FALLBACK_PAGE_TOKENS = 3_000
FALLBACK_TURN_TOKENS = 15_000


class TableReadingBudget:
    """How many tokens of table rows one page and one answer may hand the model, counted as the loop counts them:
    CSV of short numbers and dates takes a token every two characters, so a page sized by characters went past the
    loop's cap on a result and lost its last rows together with the line saying where to go on."""

    @staticmethod
    def page_tokens(config: AgentConfig) -> int:
        if not isinstance(config, ToolLoopFields):
            return FALLBACK_PAGE_TOKENS
        return int(config.tool_loop.max_result_tokens * PAGE_SHARE_OF_RESULT)

    @staticmethod
    def turn_tokens(config: AgentConfig) -> int:
        if not isinstance(config, ConversationFields):
            return FALLBACK_TURN_TOKENS
        return int(config.input_budget * TURN_SHARE_OF_INPUT)

    @staticmethod
    def counter(config: AgentConfig) -> Callable[[str], list[int]]:
        """The tokenizer the loop caps a result with."""
        if isinstance(config, ConversationFields):
            return config.llm.token_counter
        return get_tokenizer()

    @staticmethod
    async def left(run_context: RunContext, turn_tokens: int) -> int:
        return max(turn_tokens - await run_context.get(READ_TOKENS_KEY, 0), 0)

    @staticmethod
    async def grant(run_context: RunContext, wanted: int, turn_tokens: int) -> int:
        """Up to `wanted` tokens of what this answer has left, taken in one step: several pages of one round are read
        side by side, and each must count the others."""
        granted = 0

        def taken(used: int) -> int:
            nonlocal granted
            granted = max(min(wanted, turn_tokens - used), 0)
            return used + granted

        await run_context.update(READ_TOKENS_KEY, taken, 0)
        return granted
