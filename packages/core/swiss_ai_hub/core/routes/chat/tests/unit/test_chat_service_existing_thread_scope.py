"""A message continuing a thread is refused when the thread holds an agent outside the sending API token's scope."""

from datetime import datetime

import pytest
from fastapi import HTTPException

from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.routes.chat.chat_service import ChatService
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

pytestmark = pytest.mark.beanie

HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]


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
