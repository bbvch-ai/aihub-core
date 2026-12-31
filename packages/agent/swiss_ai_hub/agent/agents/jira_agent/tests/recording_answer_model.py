"""The answer model as `display_llm_stream` drives it: scripted deltas, the provider's stop reason on the last chunk,
and every prompt it was sent kept."""

from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

from llama_index.core.base.llms.types import ChatMessage


class RecordingAnswerModel:
    def __init__(self, deltas: list[str], finish_reason: str | None = "stop", max_tokens: int | None = 32768):
        self._deltas = deltas
        self._finish_reason = finish_reason
        self.max_tokens = max_tokens
        self.callback_manager = SimpleNamespace(handlers=[])
        self.prompts: list[list[ChatMessage]] = []

    async def astream_chat(self, messages: list[ChatMessage], **_: Any) -> AsyncIterator[SimpleNamespace]:
        self.prompts.append(messages)
        deltas, finish_reason = self._deltas, self._finish_reason

        async def chunks() -> AsyncIterator[SimpleNamespace]:
            for index, delta in enumerate(deltas):
                last = index == len(deltas) - 1
                choice = SimpleNamespace(finish_reason=finish_reason if last else None)
                yield SimpleNamespace(delta=delta, raw=SimpleNamespace(choices=[choice]))
            if not deltas:
                yield SimpleNamespace(
                    delta="", raw=SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish_reason)])
                )

        return chunks()
