from typing import Any

from llama_index.core.base.llms.types import ChatResponse
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall


class StreamedToolCalls:
    """The tool calls of a streamed answer, put together from every delta of every chunk. llama-index keeps only a
    chunk's first delta, and a provider that streams parallel calls in one chunk (Kimi-K2.6 through LiteLLM sends them
    all at once) lost every call but the first, so the model read a table one page per decision."""

    def __init__(self) -> None:
        self._calls: dict[int, ChoiceDeltaToolCall] = {}
        self._assembled_by_llama_index: list[Any] | None = None

    def add(self, chunk: ChatResponse) -> None:
        """A chunk without the provider's raw deltas (another client, a test double) keeps llama-index's own list."""
        deltas = StreamedToolCalls._deltas(chunk.raw)
        if deltas is None:
            self._assembled_by_llama_index = (
                chunk.message.additional_kwargs.get("tool_calls") or self._assembled_by_llama_index
            )
            return
        for delta in deltas:
            self._merge(delta)

    def calls(self) -> list[Any] | None:
        if self._calls:
            return [self._calls[index] for index in sorted(self._calls)]
        return self._assembled_by_llama_index

    def _merge(self, delta: ChoiceDeltaToolCall) -> None:
        known = self._calls.get(delta.index)
        if known is None:
            self._calls[delta.index] = delta.model_copy(deep=True)
            return
        known.id = known.id or delta.id
        known.type = known.type or delta.type
        if delta.function is None:
            return
        if known.function is None:
            known.function = delta.function.model_copy(deep=True)
            return
        known.function.name = known.function.name or delta.function.name
        known.function.arguments = (known.function.arguments or "") + (delta.function.arguments or "")

    @staticmethod
    def _deltas(raw: Any) -> list[ChoiceDeltaToolCall] | None:
        choices = getattr(raw, "choices", None)
        if not isinstance(choices, list):
            return None
        if not choices:
            return []
        delta = getattr(choices[0], "delta", None)
        return list(getattr(delta, "tool_calls", None) or [])
