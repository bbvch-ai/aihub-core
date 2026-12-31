"""A message continuing a thread is refused when the thread holds an agent outside the sending API token's scope."""

from datetime import datetime

import pytest
from fastapi import HTTPException

from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.routes.chat.chat_service import ChatService
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

pytestmark = pytest.mark.beanie

HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]


@pytest.fixture(autouse=True)
def speakers(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[tuple[str, str]]]:
    """The agents with events per thread, which the scope must cover besides those stored on the thread."""
    by_thread: dict[str, list[tuple[str, str]]] = {}
    monkeypatch.setattr(
        PersistedAgentEventEntity,
        "agents_by_thread",
        classmethod(lambda cls, thread_ids: {t: by_thread[t] for t in thread_ids if t in by_thread}),
    )
    return by_thread


async def _thread_with(*agent_ids: str) -> ThreadEntity:
    return await ThreadEntity(
        name="chat",
        users=[User(user_id=fake_user().id)],
        agents=[AgentInstanceRef(agent_class="RAGAgent", agent_id=agent_id) for agent_id in agent_ids],
        created_at=datetime(2026, 1, 1),
    ).insert()


def _user(token_scope: list[str] | None):
    user = fake_user()
    user.token_scope = token_scope
    return user


async def test_a_thread_within_the_scope_is_continued() -> None:
    thread = await _thread_with("hr-bot")

    continued = await ChatService.existing_thread_of(_user(HR_BOT_SCOPE), thread.id)

    assert continued.id == thread.id


async def test_a_thread_holding_an_agent_outside_the_scope_is_refused() -> None:
    thread = await _thread_with("hr-bot", "finance-bot")

    with pytest.raises(HTTPException) as refused:
        await ChatService.existing_thread_of(_user(HR_BOT_SCOPE), thread.id)

    assert refused.value.status_code == 403


async def test_without_a_scope_any_of_the_users_threads_is_continued() -> None:
    thread = await _thread_with("hr-bot", "finance-bot")

    continued = await ChatService.existing_thread_of(_user(None), thread.id)

    assert continued.id == thread.id


async def test_a_thread_where_an_agent_outside_the_scope_spoke_is_refused(speakers) -> None:
    """A chat that switched agents keeps only its first agent on the thread; the other one's replies are events."""
    thread = await _thread_with("hr-bot")
    speakers[str(thread.id)] = [("RAGAgent", "hr-bot"), ("RAGAgent", "finance-bot")]

    with pytest.raises(HTTPException) as refused:
        await ChatService.existing_thread_of(_user(HR_BOT_SCOPE), thread.id)

    assert refused.value.status_code == 403


async def test_a_full_access_token_does_not_look_up_who_spoke(speakers, monkeypatch: pytest.MonkeyPatch) -> None:
    thread = await _thread_with("hr-bot", "finance-bot")
    monkeypatch.setattr(PersistedAgentEventEntity, "agents_by_thread", classmethod(lambda cls, ids: pytest.fail()))

    continued = await ChatService.existing_thread_of(_user(["aihub.admin.>"]), thread.id)

    assert continued.id == thread.id
