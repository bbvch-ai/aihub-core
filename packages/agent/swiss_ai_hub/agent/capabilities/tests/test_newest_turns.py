"""`NewestTurns.within`, moved out of `Conversation.fit` so blueprints that add history behind their own context share
it. Counted with one token per word, so the costs below are exact."""

from llama_index.core.base.llms.types import ChatMessage, MessageRole

from swiss_ai_hub.agent.capabilities.conversation.newest_turns import NewestTurns


def _words(text: str) -> list[int]:
    return list(range(len(text.split())))


def _turn(role: MessageRole, words: int) -> ChatMessage:
    return ChatMessage(role=role, content=" ".join(["word"] * words))


def _cost(turn: ChatMessage) -> int:
    """`estimate_prompt_tokens` counts the role name next to the text."""
    return len(_words(turn.content or "")) + 1


def test_no_room_keeps_nothing():
    turns = [_turn(MessageRole.USER, 3)]

    assert NewestTurns.within(turns, 0, _words) == []
    assert NewestTurns.within(turns, -5, _words) == []


def test_turns_that_fit_are_kept_whole_and_in_order():
    turns = [_turn(MessageRole.USER, 3), _turn(MessageRole.ASSISTANT, 4), _turn(MessageRole.USER, 2)]

    assert NewestTurns.within(turns, 1_000, _words) == turns


def test_a_cut_never_leaves_an_assistant_or_tool_turn_first():
    first_question = _turn(MessageRole.USER, 50)
    answer = _turn(MessageRole.ASSISTANT, 5)
    tool_result = _turn(MessageRole.TOOL, 5)
    second_question = _turn(MessageRole.USER, 5)
    turns = [first_question, answer, tool_result, second_question]
    room = sum(_cost(turn) for turn in (answer, tool_result, second_question))

    kept = NewestTurns.within(turns, room, _words)

    assert kept == [second_question]


def test_a_slightly_too_long_history_loses_only_its_oldest_turns():
    oldest = _turn(MessageRole.USER, 30)
    turns = [oldest, _turn(MessageRole.ASSISTANT, 3), _turn(MessageRole.USER, 3), _turn(MessageRole.ASSISTANT, 3)]
    newer = turns[2:]
    room = sum(_cost(turn) for turn in newer) + 1

    kept = NewestTurns.within(turns, room, _words)

    assert kept == newer
