"""Whether a message asks about "my tickets": words decide whether the model is asked, and the model decides."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.generative_ai import LLMConfig

from swiss_ai_hub.agent.agents.jira_agent.jira_own_tickets import JiraOwnTickets


@pytest.mark.parametrize(
    ("message", "speaks"),
    [
        ("What are my open tickets?", True),
        ("Which tickets did I close?", True),
        ("Zeig mir alle Bugs", True),
        ("Meine Tickets?", True),
        ("Quels sont mes tickets ?", True),
        ("Quali sono i miei ticket?", True),
        ("Quali sono i ticket aperti?", False),
        ("Which tickets of Mystery are open?", False),
        ("How many bugs are open?", False),
        ("", False),
    ],
)
def test_words_of_the_first_person(message: str, speaks: bool):
    assert JiraOwnTickets.speaks_of_oneself(message) is speaks


@pytest.mark.parametrize(
    ("name", "nobody"),
    [("me", True), ("Current User", True), ("currentUser()", True), ("I", True), ("My Nguyen", False), ("", False)],
)
def test_a_first_person_word_is_no_name(name: str, nobody: bool):
    assert JiraOwnTickets.is_nobody(name) is nobody


class _Model:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []
        self.max_tokens = 0

    async def achat(self, messages: list[ChatMessage], **_: Any) -> Mock:
        self.prompts.append(messages[0].content)
        return Mock(message=ChatMessage(role=MessageRole.ASSISTANT, content=self.reply))


async def _asked(monkeypatch: pytest.MonkeyPatch, reply: str, *messages: str) -> tuple[bool, _Model]:
    model = _Model(reply)

    @asynccontextmanager
    async def cost_reporting_llm(*_: Any, **__: Any) -> AsyncIterator[_Model]:
        yield model

    monkeypatch.setattr(LLMConfig, "cost_reporting_llm", cost_reporting_llm)
    history = [ChatMessage(role=MessageRole.USER, content=message) for message in messages]
    config = LLMConfig(model_name="text-generation/gemma-4-31B-it")
    return await JiraOwnTickets.are_asked_for(history, config, AsyncMock(), None), model


@pytest.mark.asyncio
@pytest.mark.parametrize(("reply", "own"), [("Yes.", True), ("**yes**", True), ("no", False), ("", False)])
async def test_the_model_decides(monkeypatch: pytest.MonkeyPatch, reply: str, own: bool):
    asked, model = await _asked(monkeypatch, reply, "I am Anna Bär.", "What are my tickets?")

    assert asked is own
    assert model.max_tokens == 1024
    assert "user: I am Anna Bär." in model.prompts[0]
    assert "<message>\nWhat are my tickets?\n</message>" in model.prompts[0]


@pytest.mark.asyncio
async def test_an_unclear_answer_is_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    asked, _ = await _asked(monkeypatch, "Perhaps", "What are my tickets?")

    assert not asked
    assert "got no clear answer" in caplog.text


@pytest.mark.asyncio
async def test_without_such_a_word_no_model_is_asked(monkeypatch: pytest.MonkeyPatch):
    asked, model = await _asked(monkeypatch, "yes", "How many bugs are open?")

    assert (asked, model.prompts) == (False, [])
