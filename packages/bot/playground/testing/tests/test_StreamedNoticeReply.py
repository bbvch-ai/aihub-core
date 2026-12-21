import asyncio
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from microsoft_agents.activity import Activity, Channels
from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeKind, NoticeSeverity

from swiss_ai_hub.bot.bots.chat.base_chat_bot import BaseChatBot
from swiss_ai_hub.bot.bots.chat.bot_reply_stream import BotReplyStream

NOTICE = NoticeEvent(
    kind=NoticeKind.NO_ACCESSIBLE_KNOWLEDGE,
    severity=NoticeSeverity.WARNING,
    message="This agent's knowledge is not available to you.",
    hint="Ask an administrator for access.",
)


async def _chunks(*texts: str) -> AsyncGenerator[str]:
    for text in texts:
        yield text


def _bot(reply_stream: BotReplyStream) -> BaseChatBot:
    handler = MagicMock()
    handler.get_stream_completion = AsyncMock(return_value=reply_stream)
    handler.send_response_stream = AsyncMock(return_value="streamed")
    return BaseChatBot(path="/test", completion_handler=handler, handler_kwargs={})


def _turn_context() -> MagicMock:
    turn_context = MagicMock()
    turn_context.activity.channel_id = Channels.ms_teams
    turn_context.activity.conversation.id = "65f1c0ffee00000000000001"
    turn_context.activity.id = "65f1c0ffee00000000000002"
    turn_context.send_activity = AsyncMock()
    return turn_context


async def _respond(bot: BaseChatBot, turn_context: MagicMock) -> str:
    typing_task = asyncio.create_task(asyncio.sleep(0))
    return await bot._respond(turn_context, asyncio.Event(), typing_task, is_streaming=True)


@pytest.mark.asyncio
async def test_a_run_answering_only_with_a_notice_sends_the_notice_and_no_placeholder() -> None:
    bot = _bot(BotReplyStream(chunks=_chunks(), resources=SimpleNamespace(notices=[NOTICE])))
    turn_context = _turn_context()

    answer = await _respond(bot, turn_context)

    assert answer == ""
    bot.completion_handler.send_response_stream.assert_not_awaited()
    [activity] = [call.args[0] for call in turn_context.send_activity.await_args_list]
    assert isinstance(activity, Activity)
    assert not activity.text
    assert len(activity.attachments) == 1


@pytest.mark.asyncio
async def test_a_streamed_answer_keeps_its_first_chunk() -> None:
    bot = _bot(BotReplyStream(chunks=_chunks("The policy ", "grants 25 days."), resources=SimpleNamespace(notices=[])))

    answer = await _respond(bot, _turn_context())

    assert answer == "streamed"
    streamed = bot.completion_handler.send_response_stream.await_args.kwargs["response_generator"]
    assert [chunk async for chunk in streamed] == ["The policy ", "grants 25 days."]
