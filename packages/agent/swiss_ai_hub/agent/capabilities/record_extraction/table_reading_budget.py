from swiss_ai_hub.core.agents import AgentConfig

from swiss_ai_hub.agent.capabilities.conversation.conversation_fields import ConversationFields
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.capabilities.web_fetch.web_fetch_config import CHARACTERS_PER_TOKEN
from swiss_ai_hub.agent.context.run.run_context import RunContext

READ_CHARACTERS_KEY = "record_extraction_read_characters"
# A page stays under the loop's cap on one result, which would cut it mid-row; tiktoken undercounts German and French.
PAGE_SHARE_OF_RESULT = 0.75
# What one answer may read of tables: rows past this would make the loop condense earlier results into summaries,
# and the answer would no longer know which rows it covered.
TURN_SHARE_OF_INPUT = 0.5
FALLBACK_PAGE_CHARACTERS = 12_000
FALLBACK_TURN_CHARACTERS = 60_000


class TableReadingBudget:
    """How many characters of table rows one page and one answer may hand the model."""

    @staticmethod
    def page_characters(config: AgentConfig) -> int:
        if not isinstance(config, ToolLoopFields):
            return FALLBACK_PAGE_CHARACTERS
        return int(config.tool_loop.max_result_tokens * CHARACTERS_PER_TOKEN * PAGE_SHARE_OF_RESULT)

    @staticmethod
    def turn_characters(config: AgentConfig) -> int:
        if not isinstance(config, ConversationFields):
            return FALLBACK_TURN_CHARACTERS
        return int(config.input_budget * CHARACTERS_PER_TOKEN * TURN_SHARE_OF_INPUT)

    @staticmethod
    async def left(run_context: RunContext, turn_characters: int) -> int:
        return max(turn_characters - await run_context.get(READ_CHARACTERS_KEY, 0), 0)

    @staticmethod
    async def grant(run_context: RunContext, wanted: int, turn_characters: int) -> int:
        """Up to `wanted` characters of what this answer has left, taken in one step: several pages of one round are
        read side by side, and each must count the others."""
        granted = 0

        def taken(used: int) -> int:
            nonlocal granted
            granted = max(min(wanted, turn_characters - used), 0)
            return used + granted

        await run_context.update(READ_CHARACTERS_KEY, taken, 0)
        return granted
