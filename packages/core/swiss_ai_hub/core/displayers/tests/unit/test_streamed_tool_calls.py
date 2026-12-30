from llama_index.core.base.llms.types import ChatMessage, ChatResponse, MessageRole
from openai.types.chat.chat_completion_chunk import (
    ChatCompletionChunk,
    Choice,
    ChoiceDelta,
    ChoiceDeltaToolCall,
    ChoiceDeltaToolCallFunction,
)

from swiss_ai_hub.core.displayers.stream.streamed_tool_calls import StreamedToolCalls


def _delta(index: int, call_id: str | None = None, name: str | None = None, arguments: str = "") -> ChoiceDeltaToolCall:
    return ChoiceDeltaToolCall(
        index=index,
        id=call_id,
        type="function" if call_id else None,
        function=ChoiceDeltaToolCallFunction(name=name, arguments=arguments),
    )


def _chunk(*deltas: ChoiceDeltaToolCall) -> ChatResponse:
    raw = ChatCompletionChunk(
        id="c",
        created=0,
        model="m",
        object="chat.completion.chunk",
        choices=[Choice(index=0, delta=ChoiceDelta(tool_calls=list(deltas)))],
    )
    return ChatResponse(message=ChatMessage(role=MessageRole.ASSISTANT, content=""), raw=raw)


def _summary(streamed: StreamedToolCalls) -> list[tuple[str | None, str | None, str | None]]:
    return [(call.id, call.function.name, call.function.arguments) for call in streamed.calls() or []]


def test_parallel_calls_streamed_in_one_chunk_are_all_kept():
    streamed = StreamedToolCalls()

    streamed.add(
        _chunk(
            _delta(0, "a", "read_rows", '{"first_row": 1}'),
            _delta(1, "b", "read_rows", '{"first_row": 131}'),
            _delta(2, "c", "read_rows", '{"first_row": 261}'),
        )
    )

    assert _summary(streamed) == [
        ("a", "read_rows", '{"first_row": 1}'),
        ("b", "read_rows", '{"first_row": 131}'),
        ("c", "read_rows", '{"first_row": 261}'),
    ]


def test_calls_streamed_piece_by_piece_are_joined_per_index():
    streamed = StreamedToolCalls()

    for chunk in (
        _chunk(_delta(0, "a", "read_rows", '{"first_')),
        _chunk(_delta(0, arguments='row": 1}')),
        _chunk(_delta(1, "b", "aggregate", "{")),
        _chunk(_delta(1, arguments="}")),
    ):
        streamed.add(chunk)

    assert _summary(streamed) == [("a", "read_rows", '{"first_row": 1}'), ("b", "aggregate", "{}")]


def test_a_chunk_without_raw_deltas_keeps_what_llama_index_assembled():
    streamed = StreamedToolCalls()
    assembled = [_delta(0, "a", "read_rows", "{}")]

    streamed.add(
        ChatResponse(
            message=ChatMessage(role=MessageRole.ASSISTANT, content="", additional_kwargs={"tool_calls": assembled})
        )
    )
    streamed.add(ChatResponse(message=ChatMessage(role=MessageRole.ASSISTANT, content="")))

    assert streamed.calls() == assembled


def test_an_answer_without_tool_calls_has_none():
    streamed = StreamedToolCalls()

    streamed.add(_chunk())

    assert streamed.calls() is None
