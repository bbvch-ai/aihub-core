import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole

from swiss_ai_hub.core.displayers.event_displayer import EventDisplayer
from swiss_ai_hub.core.events.agent.display.chunk_event import ChunkEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_event import LLMEvent
from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
from swiss_ai_hub.core.events.agent.user.response_schema import ResponseSchema


@pytest.fixture
def publisher():
    return AsyncMock()


@pytest.fixture
def topic_manager():
    manager = Mock()
    manager.get_subject_for_display_event_in_thread.return_value = "agent.test.display.subject"
    return manager


@pytest.fixture
def displayer(publisher, topic_manager):
    return EventDisplayer(publisher=publisher, topic_manager=topic_manager)


@pytest.fixture
def llm_config():
    config = Mock()
    config.model_name = "test-model"
    config.model_dump.return_value = {"model_name": "test-model"}
    return config


def make_llm(deltas: list[str], delay_between_chunks: float = 0.0) -> Mock:
    """Fake LLM exposing only `astream_chat`, the API `display_llm_stream` must drive."""

    async def astream_chat(messages: list[ChatMessage]) -> AsyncIterator[SimpleNamespace]:
        async def gen() -> AsyncIterator[SimpleNamespace]:
            for delta in deltas:
                if delay_between_chunks:
                    await asyncio.sleep(delay_between_chunks)
                yield SimpleNamespace(delta=delta)

        return gen()

    llm = Mock()
    llm.astream_chat = astream_chat
    llm.callback_manager.handlers = []
    return llm


def published_chunk_contents(publisher: AsyncMock) -> str:
    events = [call.args[0] for call in publisher.publish_event.call_args_list]
    return "".join(event.content for event in events if isinstance(event, ChunkEvent))


@pytest.mark.asyncio
async def test_display_llm_stream_streams_chunks_and_returns_llm_event(displayer, publisher, llm_config):
    deltas = ["Hello ", "world.", " How are you?"]
    llm = make_llm(deltas)
    messages = [ChatMessage(role=MessageRole.USER, content="hi")]

    result = await displayer.display_llm_stream(llm_config, llm, messages)

    assert isinstance(result, LLMEvent)
    assert not isinstance(result, LLMStopEvent)
    assert result.output_messages[0].content == "Hello world. How are you?"
    assert result.chat_model_name == "test-model"
    assert published_chunk_contents(publisher) == "Hello world. How are you?"


@pytest.mark.asyncio
async def test_display_llm_stream_as_stop_step_returns_stop_event(displayer, llm_config):
    llm = make_llm(["Done."])
    messages = [ChatMessage(role=MessageRole.USER, content="hi")]

    result = await displayer.display_llm_stream(llm_config, llm, messages, as_stop_step=True)

    assert isinstance(result, LLMStopEvent)
    assert result.output_messages[0].content == "Done."


@pytest.mark.asyncio
async def test_display_llm_stream_does_not_block_event_loop(displayer, llm_config):
    """
    Regression test for #1631: a slow LLM stream must yield control between chunks so the
    runner keeps servicing discovery requests, NATS acks, and other runs while streaming.
    """
    llm = make_llm(["one. ", "two. ", "three. ", "four."], delay_between_chunks=0.05)
    messages = [ChatMessage(role=MessageRole.USER, content="hi")]

    heartbeats = 0

    async def heartbeat():
        nonlocal heartbeats
        while True:
            await asyncio.sleep(0.01)
            heartbeats += 1

    heartbeat_task = asyncio.create_task(heartbeat())
    try:
        await displayer.display_llm_stream(llm_config, llm, messages)
    finally:
        heartbeat_task.cancel()

    assert heartbeats >= 5


@pytest.mark.asyncio
async def test_concurrent_streams_interleave(displayer, llm_config):
    """Two concurrent runs on one agent must stream independently instead of serialising."""
    slow_llm = make_llm(["slow-a. ", "slow-b."], delay_between_chunks=0.5)
    fast_llm = make_llm(["fast."])
    messages = [ChatMessage(role=MessageRole.USER, content="hi")]

    slow_task = asyncio.create_task(displayer.display_llm_stream(llm_config, slow_llm, messages))
    await asyncio.sleep(0.01)
    fast_result = await asyncio.wait_for(displayer.display_llm_stream(llm_config, fast_llm, messages), timeout=0.4)

    assert fast_result.output_messages[0].content == "fast."
    slow_result = await slow_task
    assert slow_result.output_messages[0].content == "slow-a. slow-b."


def test_a_requested_json_shape_is_sent_as_response_format_to_a_model_with_structured_outputs():
    schema = ResponseSchema(name="invoice", json_schema={"type": "object"})
    llm = SimpleNamespace(should_use_structured_outputs=True)

    assert EventDisplayer._answer_kwargs(llm, None, schema) == {"response_format": schema.response_format()}


def test_a_model_without_structured_outputs_gets_no_response_format_and_tools_stay():
    tools = [{"type": "function", "function": {"name": "echo"}}]
    llm = SimpleNamespace(should_use_structured_outputs=False)

    assert EventDisplayer._answer_kwargs(llm, tools, ResponseSchema(name="any")) == {"tools": tools}


def make_raw_llm(chunks: list[tuple[str, object]]) -> Mock:
    """Fake LLM whose chunks carry the provider's raw chunk, as llama-index's OpenAI stream does."""

    async def astream_chat(messages: list[ChatMessage]) -> AsyncIterator[SimpleNamespace]:
        async def gen() -> AsyncIterator[SimpleNamespace]:
            for delta, raw in chunks:
                yield SimpleNamespace(delta=delta, raw=raw)

        return gen()

    llm = Mock()
    llm.astream_chat = astream_chat
    llm.callback_manager.handlers = []
    return llm


def raw_chunk(finish_reason: str | None) -> SimpleNamespace:
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish_reason)])


@pytest.mark.asyncio
async def test_an_answer_the_output_limit_cut_short_says_so(displayer, llm_config):
    llm = make_raw_llm([("Part one ", raw_chunk(None)), ("and", raw_chunk("length"))])

    result = await displayer.display_llm_stream(llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")])

    assert result.finish_reason == "length"


@pytest.mark.asyncio
async def test_a_usage_only_last_chunk_keeps_the_reason(displayer, llm_config):
    """With usage requested, the provider sends one more chunk without choices after the one that finished."""
    usage_only = SimpleNamespace(choices=[], usage=SimpleNamespace(total_tokens=3))
    llm = make_raw_llm([("Done.", raw_chunk("stop")), ("", usage_only)])

    result = await displayer.display_llm_stream(llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")])

    assert result.finish_reason == "stop"


@pytest.mark.asyncio
async def test_a_dict_shaped_raw_chunk_is_read_too(displayer, llm_config):
    llm = make_raw_llm([("Done.", {"choices": [{"finish_reason": "length"}]})])

    result = await displayer.display_llm_stream(llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")])

    assert result.finish_reason == "length"


@pytest.mark.asyncio
async def test_no_reason_reported_leaves_it_unset(displayer, llm_config):
    llm = make_llm(["Hello."])

    result = await displayer.display_llm_stream(llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")])

    assert result.finish_reason is None


@pytest.mark.asyncio
async def test_the_reason_reaches_the_stop_event(displayer, llm_config):
    llm = make_raw_llm([("Cut", raw_chunk("length"))])

    result = await displayer.display_llm_stream(
        llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")], as_stop_step=True
    )

    assert isinstance(result, LLMStopEvent)
    assert result.finish_reason == "length"
    assert LLMStopEvent.model_validate(result.model_dump()).finish_reason == "length"


@pytest.mark.asyncio
@pytest.mark.parametrize("deltas", [["Found by [JQL-1]. ", "Done."], list("Found by [JQL-1]. Done.")])
async def test_a_placeholder_is_put_back_in_what_is_shown_and_returned(
    displayer, publisher, llm_config, deltas: list[str]
):
    condition = 'text ~ "a.b" AND status = Done'

    result = await displayer.display_llm_stream(
        llm_config,
        make_llm(deltas),
        [ChatMessage(role=MessageRole.USER, content="[JQL-1]")],
        placeholders={"[JQL-1]": condition},
    )

    assert result.output_messages[0].content == f"Found by {condition}. Done."
    assert published_chunk_contents(publisher) == f"Found by {condition}. Done."
    assert result.input_messages[0].content == "[JQL-1]"


@pytest.mark.asyncio
async def test_a_stream_that_ends_in_half_a_placeholder_loses_nothing(displayer, publisher, llm_config):
    result = await displayer.display_llm_stream(
        llm_config,
        make_llm(["See ", "[JQ"]),
        [ChatMessage(role=MessageRole.USER, content="hi")],
        placeholders={"[JQL-1]": "x"},
    )

    assert result.output_messages[0].content == "See [JQ"
    assert published_chunk_contents(publisher) == "See [JQ"


@pytest.mark.asyncio
@pytest.mark.parametrize("placeholders", [None, {}])
async def test_a_stream_without_placeholders_is_shown_chunk_by_chunk_as_before(
    displayer, publisher, llm_config, placeholders: dict[str, str] | None
):
    llm = make_llm(["<think>why.</think>", "[JQL-1", "]. ", "End"])

    result = await displayer.display_llm_stream(
        llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")], placeholders=placeholders
    )

    assert result.output_messages[0].content == "<think>why.</think>[JQL-1]. End"
    events = [call.args[0] for call in publisher.publish_event.call_args_list]
    assert [event.content for event in events if type(event) is ChunkEvent] == ["[JQL-1].", " End"]


@pytest.mark.asyncio
@pytest.mark.parametrize("pieces", [1, 5, 1_000])
async def test_a_made_up_ticket_link_is_corrected_in_what_is_shown_and_returned(
    displayer, publisher, llm_config, pieces: int
):
    """The text put back for a placeholder stays as typed, and so do the links of a tool result and the question."""
    typed = 'text ~ "https://jira.example.com/browse/ENG-9"'
    seen = ["https://other.test/browse/ABC-1", "https://old.test/browse/ABC-2"]
    answer = (
        f"[JQL-1]: {seen[0]}, {seen[1]} and [ENG-7](https://jira.example.com/browse/ENG-7), https://x.test/browse/ENG-8"
    )

    result = await displayer.display_llm_stream(
        llm_config,
        make_llm([answer[start : start + pieces] for start in range(0, len(answer), pieces)]),
        [
            ChatMessage(role=MessageRole.USER, content=f"What of {seen[0]}?"),
            ChatMessage(role=MessageRole.ASSISTANT, content=None, additional_kwargs={"tool_calls": []}),
            ChatMessage(role=MessageRole.TOOL, content=f"ENG-7 copies {seen[1]}"),
        ],
        as_stop_step=True,
        placeholders={"[JQL-1]": typed},
        ticket_site="https://acme.atlassian.net",
    )

    expected = (
        f"{typed}: {seen[0]}, {seen[1]} and [ENG-7](https://acme.atlassian.net/browse/ENG-7), "
        "https://acme.atlassian.net/browse/ENG-8"
    )
    assert result.output_messages[0].content == expected
    assert published_chunk_contents(publisher) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("ticket_site", [None, ""])
async def test_without_a_ticket_site_links_and_chunks_stay_as_the_model_sent_them(
    displayer, publisher, llm_config, ticket_site: str | None
):
    llm = make_llm(["See https://x.test/browse/EN", "G-7. ", "End h"])

    result = await displayer.display_llm_stream(
        llm_config, llm, [ChatMessage(role=MessageRole.USER, content="hi")], ticket_site=ticket_site
    )

    assert result.output_messages[0].content == "See https://x.test/browse/ENG-7. End h"
    assert published_chunk_contents(publisher) == "See https://x.test/browse/ENG-7. End h"
