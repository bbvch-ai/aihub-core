from llama_index.core.base.llms.types import ChatMessage, MessageRole

from swiss_ai_hub.agent.capabilities.tool_loop.request_changes import RequestChanges
from swiss_ai_hub.agent.context.run.run_context import RunContext


class UserText:
    """The user's own words, which tell a folder the user wrote from one a model wrote."""

    @staticmethod
    def turns(history: list[ChatMessage]) -> str:
        """Everything the user wrote in the conversation, so a folder typed in an earlier turn still counts as typed."""
        return "\n".join(message.content or "" for message in history if message.role == MessageRole.USER)

    @staticmethod
    async def in_run(history: list[ChatMessage], run_context: RunContext) -> str:
        """The conversation's user turns, and what the user typed when a tool call of this run asked them."""
        changes = await RequestChanges.noted(run_context)
        typed = [change.user_words for change in changes.values() if change.user_words]
        return "\n".join([UserText.turns(history), *typed])
