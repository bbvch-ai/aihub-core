"""A tool loop that outgrew the prompt is condensed before the model decides again: earlier thinking first, then
earlier results, each keeping its place, then the conversation before the request, and only as a last resort dropping
old results. The request and the latest round of results are never touched."""

from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    Message,
    TextContent,
    ToolCallsDecidedEvent,
    ToolDefinition,
    ToolLoopCondensedEvent,
    ToolLoopIterationEvent,
    ToolLoopMode,
    ToolLoopState,
    ToolResultEvent,
)

from swiss_ai_hub.agent.capabilities.tool_loop.request_changes import RequestChanges
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop, fits_the_prompt, outgrew_the_prompt
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_condenser import ToolLoopCondenser
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

T = AgentLocaleHandler("en")


def _counter(text: str) -> list[str]:
    return text.split()


def _llm(summary: str = "short") -> MagicMock:
    @asynccontextmanager
    async def cost_reporting_llm(*_args: Any, **_kwargs: Any):
        yield MagicMock(achat=AsyncMock(return_value=MagicMock(message=MagicMock(content=summary))))

    llm = MagicMock()
    llm.cost_reporting_llm = cost_reporting_llm
    llm.token_counter = _counter
    return llm


def _calling(*tool_call_ids: str) -> Message:
    return Message(
        role="assistant",
        contents=[],
        tool_calls=[
            {"id": tool_call_id, "type": "function", "function": {"name": "search", "arguments": "{}"}}
            for tool_call_id in tool_call_ids
        ],
    )


def _result(tool_call_id: str, words: int) -> Message:
    return Message(
        role="tool", tool_call_id=tool_call_id, name="search", contents=[TextContent(text=" ".join(["fact"] * words))]
    )


def _conversation(earlier_words: int = 0) -> list[Message]:
    earlier = (
        [
            Message.from_string(role="user", content=" ".join(["earlier"] * earlier_words)),
            Message.from_string(role="assistant", content="earlier answer"),
        ]
        if earlier_words
        else []
    )
    return [
        Message.from_string(role="system", content="You are helpful."),
        *earlier,
        Message.from_string(role="user", content="What changed in Q1?"),
        _calling("c1"),
        _result("c1", 400),
        _calling("c2"),
        _result("c2", 50),
    ]


def _state(messages: list[Message]) -> ToolLoopState:
    return ToolLoopState(messages=messages, mode=ToolLoopMode.ANSWER, needs_condensing=True)


async def _condense(messages: list[Message], budget: int, summary: str = "short") -> tuple[ToolLoopState, MagicMock]:
    displayer = MagicMock(spec=EventDisplayer, display_event=AsyncMock())
    condenser = ToolLoopCondenser(_llm(summary), budget, displayer, T, user=None)
    return await condenser.condense(_state(messages)), displayer


@pytest.mark.asyncio
async def test_earlier_results_are_condensed_in_place_and_the_latest_round_kept():
    state, displayer = await _condense(_conversation(), budget=200)

    contents = [message.content for message in state.messages]
    assert contents[3] == "[Condensed earlier result] short"
    assert state.messages[3].tool_call_id == "c1"
    assert contents[5] == " ".join(["fact"] * 50)
    assert not state.needs_condensing
    event = displayer.display_event.await_args.args[0]
    assert isinstance(event, ToolLoopCondensedEvent)
    assert (event.condensed_results, event.condensed_turns) == (1, 0)
    assert event.tokens_after < event.tokens_before


@pytest.mark.asyncio
async def test_the_conversation_before_the_request_becomes_one_summary_when_results_are_not_enough():
    state, displayer = await _condense(_conversation(earlier_words=400), budget=200)

    roles = [message.role for message in state.messages]
    assert roles[:2] == ["system", "user"]
    assert "system" not in roles[1:]
    assert state.messages[0].content.startswith("You are helpful.\n\nSummary of the earlier conversation:")
    assert state.messages[1].content == "What changed in Q1?"
    assert displayer.display_event.await_args.args[0].condensed_turns == 2


@pytest.mark.asyncio
async def test_what_the_user_changed_about_the_request_survives_condensing():
    messages = RequestChanges.into(_conversation(earlier_words=400), ["(My request is now Q2.)"])

    state, _ = await _condense(messages, budget=200)

    assert [message.role for message in state.messages[:2]] == ["system", "user"]
    assert state.messages[1].content == "What changed in Q1?\n\n(My request is now Q2.)"
    assert [message.tool_call_id for message in state.messages if message.role == "tool"] == ["c1", "c2"]


@pytest.mark.asyncio
async def test_a_result_an_earlier_round_condensed_is_not_summarised_again():
    messages = _conversation()
    messages[3] = messages[3].model_copy(update={"contents": [TextContent(text="[Condensed earlier result] old")]})
    condenser = ToolLoopCondenser(_llm(), 30, MagicMock(spec=EventDisplayer, display_event=AsyncMock()), T, user=None)
    condenser._summarise_result = AsyncMock(return_value="again")

    await condenser.condense(_state(messages))

    condenser._summarise_result.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_results_are_dropped_only_when_condensing_cannot_make_room():
    state, _ = await _condense(_conversation(), budget=120, summary=" ".join(["long"] * 300))

    assert "removed to fit the context" in state.messages[3].content
    assert state.messages[5].content == " ".join(["fact"] * 50)


def test_a_conversation_outgrows_the_prompt_by_its_size():
    assert ToolLoopCondenser.outgrown(_conversation(), [], 200, _counter)
    assert not ToolLoopCondenser.outgrown(_conversation(), [], 10_000, _counter)


def test_the_thinking_sent_back_with_a_tool_call_counts():
    thinking = _calling("c1").model_copy(update={"reasoning_content": "first the budget"})

    assert (
        ToolLoopCondenser.size([thinking], [], _counter) == ToolLoopCondenser.size([_calling("c1")], [], _counter) + 3
    )


def _thinking_conversation(rounds: int = 8, thinking: int = 3_000) -> list[Message]:
    messages = [Message.from_string(role="user", content="What changed in Q1?")]
    for number in range(rounds):
        calling = _calling(f"c{number}").model_copy(update={"reasoning_content": " ".join(["think"] * thinking)})
        messages += [calling, _result(f"c{number}", 1_500)]
    return messages


def _thinking_left(state: ToolLoopState) -> list[int]:
    return [len((message.reasoning_content or "").split()) for message in state.messages if message.tool_calls]


@pytest.mark.asyncio
async def test_earlier_thinking_goes_first_and_no_summary_follows_when_that_is_enough():
    messages = _thinking_conversation()

    state, displayer = await _condense(messages, budget=24_000)

    assert _thinking_left(state) == [0] * 7 + [3_000]
    assert [message.content for message in state.messages] == [message.content for message in messages]
    assert not state.needs_condensing
    event = displayer.display_event.await_args.args[0]
    assert event.description == "Left out earlier thinking to fit the conversation"
    assert (event.condensed_results, event.condensed_turns) == (0, 0)
    assert event.tokens_after <= 24_000 < event.tokens_before


@pytest.mark.asyncio
async def test_results_are_condensed_when_dropping_earlier_thinking_is_not_enough():
    state, displayer = await _condense(_thinking_conversation(), budget=8_000)

    results = [message.content for message in state.messages if message.role == "tool"]
    assert results == ["[Condensed earlier result] short"] * 7 + [" ".join(["fact"] * 1_500)]
    assert _thinking_left(state) == [0] * 7 + [3_000]
    event = displayer.display_event.await_args.args[0]
    assert (event.description, event.condensed_results) == ("Condensed earlier results to fit the conversation", 7)


@pytest.mark.asyncio
async def test_the_latest_thinking_goes_before_the_latest_results_and_the_tools():
    tool = ToolDefinition(name="search", description="Searches.", parameters={"type": "object"})
    state = _state(_thinking_conversation(rounds=1)).model_copy(update={"tools": [tool]})
    displayer = MagicMock(spec=EventDisplayer, display_event=AsyncMock())
    condenser = ToolLoopCondenser(_llm(), 2_000, displayer, T, user=None)

    condensed = await condenser.condense(state)

    assert _thinking_left(condensed) == [0]
    assert condensed.messages[-1].content == " ".join(["fact"] * 1_500)
    assert condensed.tools == [tool]
    description = displayer.display_event.await_args.args[0].description
    assert description == "Left out earlier thinking to fit the conversation"


@pytest.mark.asyncio
async def test_a_state_without_thinking_is_condensed_as_before():
    """The caller found the state too long, though the task model may count fewer tokens than the profile's model."""
    state, displayer = await _condense(_conversation(), budget=10_000)

    assert state.messages[3].content == "[Condensed earlier result] short"
    assert displayer.display_event.await_args.args[0].condensed_results == 1


@pytest.mark.asyncio
async def test_a_state_too_large_for_an_event_loses_more_than_its_thinking():
    messages = _thinking_conversation(rounds=3, thinking=10)
    messages[2] = _result("c0", 200_000)

    state, _ = await _condense(messages, budget=10_000_000)

    assert state.messages[2].content == "[Condensed earlier result] short"
    assert not ToolLoopCondenser.oversized(state)


@pytest.mark.asyncio
async def test_condensing_and_deciding_never_both_take_an_iteration():
    over = ToolLoopIterationEvent(state=_state(_conversation()))
    fitted = ToolLoopIterationEvent(state=_state(_conversation()).model_copy(update={"needs_condensing": False}))

    assert (await outgrew_the_prompt(over), await fits_the_prompt(over)) == (True, False)
    assert (await outgrew_the_prompt(fitted), await fits_the_prompt(fitted)) == (False, True)


@pytest.mark.asyncio
async def test_a_latest_round_that_alone_outgrows_the_prompt_is_cut_to_fit():
    messages = [
        Message.from_string(role="system", content="You are helpful."),
        Message.from_string(role="user", content="What changed in Q1?"),
        _calling("c1"),
        _result("c1", 400),
    ]

    state, displayer = await _condense(messages, budget=200)

    assert "cut to fit the context" in state.messages[3].content
    assert not ToolLoopCondenser.outgrown(state.messages, [], 220, _counter)
    assert displayer.display_event.await_args.args[0].tokens_after <= 200


@pytest.mark.asyncio
async def test_nothing_is_announced_when_nothing_could_be_condensed():
    messages = [Message.from_string(role="system", content=" ".join(["rules"] * 300))]

    state, displayer = await _condense(messages, budget=100)

    displayer.display_event.assert_not_awaited()
    assert state.messages == messages


@pytest.mark.asyncio
async def test_a_condensed_result_is_not_condensed_again_in_a_later_round():
    first, _ = await _condense(_conversation(), budget=200)
    later = first.model_copy(
        update={"messages": [*first.messages, _calling("c3"), _result("c3", 400)], "needs_condensing": True}
    )
    llm = _llm()
    condenser = ToolLoopCondenser(llm, 200, MagicMock(spec=EventDisplayer, display_event=AsyncMock()), T, user=None)
    summarised: list[str] = []

    async def summarise(request: str, message: Message) -> str:
        summarised.append(message.tool_call_id)
        return "short"

    condenser._summarise_result = summarise  # type: ignore[method-assign]
    await condenser.condense(later)

    assert summarised == ["c2"]


@pytest.mark.asyncio
async def test_tool_schemas_that_leave_the_latest_result_no_room_give_way_to_it():
    messages = [
        Message.from_string(role="system", content="You are helpful."),
        Message.from_string(role="user", content="What changed in Q1?"),
        _calling("c1"),
        _result("c1", 50),
    ]
    tool = ToolDefinition(name="search", description=" ".join(["search"] * 300), parameters={"type": "object"})
    state = ToolLoopState(messages=messages, tools=[tool], mode=ToolLoopMode.ANSWER, needs_condensing=True)
    condenser = ToolLoopCondenser(_llm(), 200, MagicMock(spec=EventDisplayer, display_event=AsyncMock()), T, user=None)

    condensed = await condenser.condense(state)

    assert condensed.tools == []
    assert condensed.messages[3].content == " ".join(["fact"] * 50)


@pytest.mark.asyncio
async def test_tool_schemas_that_leave_the_latest_result_some_room_stay_offered():
    messages = [
        Message.from_string(role="system", content="You are helpful."),
        Message.from_string(role="user", content="What changed in Q1?"),
        _calling("c1"),
        _result("c1", 400),
    ]
    tool = ToolDefinition(name="search", description=" ".join(["search"] * 50), parameters={"type": "object"})
    state = ToolLoopState(messages=messages, tools=[tool], mode=ToolLoopMode.ANSWER, needs_condensing=True)
    condenser = ToolLoopCondenser(_llm(), 200, MagicMock(spec=EventDisplayer, display_event=AsyncMock()), T, user=None)

    condensed = await condenser.condense(state)

    assert condensed.tools == [tool]
    assert "cut to fit the context" in condensed.messages[3].content
    assert condensed.messages[3].content.startswith("fact")


@pytest.mark.asyncio
async def test_a_prompt_too_large_even_alone_lets_the_model_answer_without_tools():
    messages = [Message.from_string(role="user", content="What changed in Q1?")]
    tool = ToolDefinition(name="search", description=" ".join(["search"] * 400), parameters={"type": "object"})
    state = ToolLoopState(messages=messages, tools=[tool], mode=ToolLoopMode.ANSWER, needs_condensing=True)
    condenser = ToolLoopCondenser(_llm(), 100, MagicMock(spec=EventDisplayer, display_event=AsyncMock()), T, user=None)

    condensed = await condenser.condense(state)

    assert condensed.tools == []
    assert not condensed.needs_condensing


_CONTRACT = "Die Kündigungsfrist beträgt drei Monate zum Monatsende; die Haftung für Schäden ist begrenzt. "


@pytest.mark.asyncio
async def test_thirty_long_reads_never_carry_an_event_past_the_brokers_limit():
    """The worst the extraction agent's discovery reaches: `max_tool_calls` reads of a long German contract, each
    about 12,000 characters, with every event serialized as it goes on the wire."""
    displayer = MagicMock(spec=EventDisplayer, display_event=AsyncMock())
    condenser = ToolLoopCondenser(_llm(), 10_000_000, displayer, T, user=None)
    read = (_CONTRACT * (12_000 // len(_CONTRACT) + 1))[:12_000]
    state = ToolLoopState(
        messages=[Message.from_string(role="user", content="Kündigungsfristen aller Verträge")],
        mode=ToolLoopMode.GATHER,
        hands_back_results=False,
    )
    largest = 0
    for call in range(30):
        decided = ToolCallsDecidedEvent(
            state=state.model_copy(update={"messages": [*state.messages, _calling(f"c{call}")]}),
            tool_call_ids=[f"c{call}"],
        )
        result = Message(role="tool", tool_call_id=f"c{call}", name="read", contents=[TextContent(text=read)])
        state = decided.state.model_copy(update={"messages": [*decided.state.messages, result]})
        state = state.model_copy(update={"needs_condensing": ToolLoopCondenser.oversized(state)})
        joined = ToolLoopIterationEvent(state=state)
        largest = max(largest, len(decided.model_dump_json()), len(joined.model_dump_json()))
        if state.needs_condensing:
            state = await condenser.condense(state)

    assert largest < 1_000_000
    assert displayer.display_event.await_count > 0


def test_a_gathering_loop_that_hands_nothing_back_keeps_no_results():
    state = ToolLoopState(messages=[], mode=ToolLoopMode.GATHER, hands_back_results=False)
    result = ToolResultEvent(tool_call_id="c1", name="read", content="text")

    assert ToolLoop._gathered(state, [result]) == []
    assert ToolLoop._gathered(state.model_copy(update={"hands_back_results": True}), [result]) != []
