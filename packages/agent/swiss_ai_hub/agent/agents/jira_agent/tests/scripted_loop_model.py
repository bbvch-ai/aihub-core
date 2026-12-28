"""The profile's one model as a script for a whole turn with tool loop mode: it decides on tools and answers, writes the
conditions, and answers yes-or-no questions and questions on pictures."""

import json
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

from llama_index.core.base.llms.types import ChatMessage, ChatResponse, MessageRole
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall, ChoiceDeltaToolCallFunction

from swiss_ai_hub.agent.agents.jira_agent.tests.scripted_query_model import ScriptedQueryModel

Turn = str | tuple[str, str] | list[tuple[str, dict[str, Any]]]


class ScriptedLoopModel(ScriptedQueryModel):
    def __init__(self) -> None:
        super().__init__()
        self.turns: list[Turn] = []
        """What the model does next: a text it answers with, alone or with its finish reason, or the tools it calls
        with their arguments."""
        self.replies: list[str] = []
        """What it answers to calls that do not stream."""
        self.finish_reason = "stop"
        self.decisions: list[list[ChatMessage]] = []
        self.offered: list[list[str]] = []
        self.asked: list[ChatMessage] = []
        self.callback_manager = SimpleNamespace(handlers=[])
        self.additional_kwargs: dict[str, Any] = {}

    async def achat(self, messages: list[ChatMessage], **_: Any) -> ChatResponse:
        self.asked += messages
        return ChatResponse(message=ChatMessage(role=MessageRole.ASSISTANT, content=self.replies.pop(0)))

    async def astream_chat(self, messages: list[ChatMessage], **kwargs: Any) -> AsyncIterator[SimpleNamespace]:
        self.decisions.append(messages)
        self.offered.append([tool["function"]["name"] for tool in kwargs.get("tools") or []])
        return self._chunks(self.turns.pop(0))

    async def _chunks(self, turn: Turn) -> AsyncIterator[SimpleNamespace]:
        """Texts arrive in pieces of five characters, so the address of a ticket is split over several."""
        if not isinstance(turn, list):
            text, finish_reason = turn if isinstance(turn, tuple) else (turn, self.finish_reason)
            for start in range(0, len(text), 5):
                yield self._chunk(text[start : start + 5])
            yield self._chunk("", finish_reason=finish_reason)
            return
        calls = [
            ChoiceDeltaToolCall(
                index=index,
                id=f"call-{len(self.decisions)}-{index}",
                type="function",
                function=ChoiceDeltaToolCallFunction(name=name, arguments=json.dumps(arguments)),
            )
            for index, (name, arguments) in enumerate(turn)
        ]
        yield self._chunk("", tool_calls=calls, finish_reason="tool_calls")

    @staticmethod
    def _chunk(text: str, tool_calls: list[Any] | None = None, finish_reason: str | None = None) -> SimpleNamespace:
        choice = SimpleNamespace(delta=SimpleNamespace(tool_calls=tool_calls), finish_reason=finish_reason)
        return SimpleNamespace(delta=text, raw=SimpleNamespace(choices=[choice]))
