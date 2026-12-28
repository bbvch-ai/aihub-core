"""The thinking behind a tool call goes back to the model that thought it, and nowhere else."""

from typing import Any

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole, TextBlock, ThinkingBlock
from llama_index.llms.openai.utils import to_openai_message_dict

from swiss_ai_hub.core.events.agent.semantic.llm.message import Message

CALLS = [{"id": "call-1", "type": "function", "function": {"name": "count", "arguments": "{}"}}]
THINKING = "\nThe user wants a number.\n\nI count. "


def _turn(*thinking: str | None, tool_calls: list[dict[str, Any]] | None = None) -> ChatMessage:
    return ChatMessage(
        role=MessageRole.ASSISTANT,
        blocks=[*(ThinkingBlock(content=part) for part in thinking), TextBlock(text="I look it up.")],
        additional_kwargs={"tool_calls": tool_calls} if tool_calls else {},
    )


def _sent(message: Message) -> dict[str, Any]:
    return dict(to_openai_message_dict(message.to_llama_index()))


def test_the_thinking_of_a_tool_call_is_stored_and_sent_unchanged():
    stored = Message.from_llama_index(_turn(THINKING[:10], THINKING[10:], tool_calls=CALLS))
    loaded = Message.model_validate_json(stored.model_dump_json())

    assert loaded.reasoning_content == THINKING
    sent = _sent(loaded)
    assert (sent["reasoning_content"], sent["tool_calls"]) == (THINKING, CALLS)
    assert (loaded.content, sent["content"]) == ("I look it up.", "I look it up.")


def test_an_answer_keeps_no_thinking():
    stored = Message.from_llama_index(_turn(THINKING))

    assert stored.reasoning_content is None
    assert "reasoning_content" not in _sent(Message(role="assistant", reasoning_content=THINKING))


@pytest.mark.parametrize("blank", [None, "", " ", "\n"])
def test_blank_thinking_is_never_sent(blank: str | None):
    """Ministral answers 400 as soon as the key is there."""
    streamed = Message.from_llama_index(_turn(blank, tool_calls=CALLS))
    stored = Message(role="assistant", tool_calls=CALLS, reasoning_content=blank)

    for message in (streamed, stored):
        assert "reasoning_content" not in message.to_llama_index().additional_kwargs
        assert "reasoning_content" not in _sent(message)


def test_a_prompt_does_not_carry_the_thinking_into_the_events():
    prompt = Message(role="assistant", tool_calls=CALLS, reasoning_content=THINKING).to_llama_index()

    assert Message.from_llama_index(prompt).reasoning_content is None


def test_a_message_stored_before_the_field_existed_still_loads():
    assert Message.model_validate({"role": "assistant", "tool_calls": CALLS}).reasoning_content is None
