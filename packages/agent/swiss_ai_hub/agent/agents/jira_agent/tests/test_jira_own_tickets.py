"""Whether a message asks about "my tickets": words decide whether the model is asked, and the model decides."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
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
    def __init__(self, replies: list[str | None]) -> None:
        self.replies = replies
        self.prompts: list[str] = []
        self.max_tokens = 32768

    async def achat(self, messages: list[ChatMessage], **_: Any) -> Mock:
        self.prompts.append(messages[0].content)
        return Mock(message=ChatMessage(role=MessageRole.ASSISTANT, content=self.replies.pop(0)))


async def _asked(
    monkeypatch: pytest.MonkeyPatch, replies: list[str | None], *messages: str, language: str = "en"
) -> tuple[JiraErrorReply | None, _Model]:
    model = _Model(replies)

    @asynccontextmanager
    async def cost_reporting_llm(*_: Any, **__: Any) -> AsyncIterator[_Model]:
        yield model

    monkeypatch.setattr(LLMConfig, "cost_reporting_llm", cost_reporting_llm)
    history = [ChatMessage(role=MessageRole.USER, content=message) for message in messages]
    config = LLMConfig(model_name="text-generation/gemma-4-31B-it")
    return await JiraOwnTickets.refusal(history, config, AsyncMock(), None, LocaleHandler(language)), model


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "own"),
    [
        ("Yes.", True),
        ("**yes**", True),
        ("_Yes_", True),
        ("Ja", True),
        ("Ja, er meint seine Tickets.", True),
        ("Oui.", True),
        ("Sì", True),
        ("Si.", True),
        ("The user means their own tickets, so yes", True),
        ("no", False),
        ("Nein", False),
        ("Non.", False),
        ("Answer: no", False),
        ('{"answer": "no"}', False),
        ("The user asks about bugs, so no.", False),
        ("No\nThe user asks about bugs", False),
        ("Die Frage geht um Bugs, also nein.", False),
    ],
)
async def test_the_model_decides(monkeypatch: pytest.MonkeyPatch, reply: str, own: bool):
    refusal, model = await _asked(monkeypatch, [reply], "I am Anna Bär.", "What are my tickets?")

    assert (refusal is not None and refusal.reason is RefusalReason.UNKNOWN_VALUE) is own
    assert model.max_tokens == 8192
    assert "user: I am Anna Bär." in model.prompts[0]
    assert "<message>\nWhat are my tickets?\n</message>" in model.prompts[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "unclear",
    [
        "",
        None,
        "Perhaps",
        "Yes or no: no",
        "Das kann ich nicht mit ja oder nein beantworten: ja oder nein.",
        "Je ne peux pas répondre par oui ou non.",
        "The user gave no name",
        "No name was given.",
        "Non ha dato il suo nome.",
        "Si l'utilisateur parle de lui, il faut son nom.",
        "L'utente si riferisce ai bug.",
        "Der Benutzer nennt ja keinen Namen",
        "Now I know",
    ],
)
async def test_without_a_clear_answer_the_model_is_asked_once_more(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, unclear: str | None
):
    refusal, model = await _asked(monkeypatch, [unclear, "no"], "Tell me the open bugs")

    assert (refusal, len(model.prompts)) == (None, 2)
    assert "got no clear answer" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "start"),
    [
        ("en", "I could not tell whether you mean your own tickets."),
        ("de", "Ich konnte nicht erkennen, ob Sie Ihre eigenen Tickets meinen."),
        ("fr", "Je n'ai pas pu déterminer si vous parlez de vos propres tickets."),
        ("it", "Non sono riuscito a capire se intende i suoi ticket."),
    ],
)
async def test_an_answer_that_never_comes_is_no_no(monkeypatch: pytest.MonkeyPatch, language: str, start: str):
    """Thinking can use up the output limit. Taken as a no, everybody's tickets could be given as the user's own."""
    refusal, model = await _asked(monkeypatch, ["", ""], "What are my tickets?", language=language)

    assert refusal is not None
    assert refusal.reason is RefusalReason.INVALID_QUERY
    assert refusal.message.startswith(start)
    assert model.replies == []


@pytest.mark.asyncio
async def test_without_such_a_word_no_model_is_asked(monkeypatch: pytest.MonkeyPatch):
    refusal, model = await _asked(monkeypatch, ["yes"], "How many bugs are open?")

    assert (refusal, model.prompts) == (None, [])
