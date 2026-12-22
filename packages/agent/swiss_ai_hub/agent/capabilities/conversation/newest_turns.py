from collections.abc import Callable
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.generative_ai import estimate_prompt_tokens, limit_chat_history


class NewestTurns:
    """The newest turns of a conversation that fit a room, for a blueprint that adds history behind its own context.

    `limit_chat_history` counts with another tokenizer and keeps its newest message even when that alone is too long,
    so its result is cut again here by the model's own count. A cut never leaves an assistant or tool turn first,
    since providers refuse a conversation that opens with one.
    """

    ROLES_THAT_CANNOT_LEAD: ClassVar[tuple[MessageRole, ...]] = (MessageRole.ASSISTANT, MessageRole.TOOL)

    @staticmethod
    def within(
        turns: Annotated[list[ChatMessage], "The conversation, oldest first, without its system head"],
        room: Annotated[int, "Tokens the kept turns may take"],
        counter: Annotated[Callable[[str], list[int]], "The model's token counter"],
    ) -> list[ChatMessage]:
        if room <= 0:
            return []
        kept = limit_chat_history(chat_history=turns, number_of_input_tokens=room)
        costs = [estimate_prompt_tokens([message], counter) for message in kept]
        total, start = sum(costs), 0
        while total > room and start < len(kept):
            total -= costs[start]
            start += 1
            while start < len(kept) and kept[start].role in NewestTurns.ROLES_THAT_CANNOT_LEAD:
                total -= costs[start]
                start += 1
        return kept[start:]
