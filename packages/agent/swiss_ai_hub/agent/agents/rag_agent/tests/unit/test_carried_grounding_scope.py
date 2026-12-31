"""A turn carries the previous turn's grounding nodes only under the same API token scope (#2653).

A node records its namespace but not its database, so it cannot be checked against a scope; a thread continued with
a narrower token than the one that retrieved the nodes must not see them.
"""

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.events.agent import RetrieverEvent
from swiss_ai_hub.core.generative_ai import IngestedNode
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.rag_agent.rag_agent import RAGAgent
from swiss_ai_hub.agent.rag.step_functions import do_persist_grounding_nodes, do_read_carried_grounding_nodes

RAG_MODULE = "swiss_ai_hub.agent.agents.rag_agent.rag_agent"

HR_SCOPE = ["aihub.user.service.agent", "aihub.user.knowledge.hr.policies"]


class _ThreadContext:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    async def set(self, key: str, value: Any) -> None:
        self.data[key] = value


def _node(node_id: str) -> IngestedNode:
    return IngestedNode(
        id=node_id,
        content="Holidays are 25 days.",
        document_id="handbook",
        source="s3://finance/reports/handbook.pdf",
        namespace="reports",
        created_at="2026-12-01T00:00:00Z",
        updated_at="2026-12-01T00:00:00Z",
        inserted_at="2026-12-01T00:00:00Z",
    )


async def _carried(found_under: list[str] | None, read_under: list[str] | None) -> list[str]:
    thread_context = _ThreadContext()
    await do_persist_grounding_nodes(thread_context, [_node("n-1"), _node("n-2"), _node("n-3")], found_under)

    return [node.id for node in await do_read_carried_grounding_nodes(thread_context, read_under)]


@pytest.mark.asyncio
async def test_unscoped_turns_carry_the_top_nodes_as_before() -> None:
    assert await _carried(None, None) == ["n-1", "n-2"]


@pytest.mark.asyncio
async def test_turns_under_the_same_scope_carry_them_whatever_its_order() -> None:
    assert await _carried(HR_SCOPE, list(reversed(HR_SCOPE))) == ["n-1", "n-2"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("found_under", "read_under"),
    [(None, HR_SCOPE), (["aihub.user.knowledge.>"], HR_SCOPE), (HR_SCOPE, None)],
    ids=["unscoped-then-scoped", "wider-then-narrower", "scoped-then-unscoped"],
)
async def test_a_turn_under_another_scope_carries_nothing(
    found_under: list[str] | None, read_under: list[str] | None
) -> None:
    assert await _carried(found_under, read_under) == []


@pytest.mark.asyncio
async def test_a_thread_with_nothing_persisted_carries_nothing() -> None:
    assert await do_read_carried_grounding_nodes(_ThreadContext(), None) == []


class TestTheRAGStepsCarryUnderTheRunsScope:
    """The RAG steps store and read the chunks under the scope of the run's own user."""

    @staticmethod
    def _user(token_scope: list[str] | None) -> UserIdentity:
        return fake_user().model_copy(update={"token_scope": token_scope})

    @staticmethod
    async def _carried_by_the_steps(found_by: UserIdentity, read_by: UserIdentity) -> list[str]:
        thread_context = _ThreadContext()
        await RAGAgent().persist_grounding_nodes_step(
            _=MagicMock(),
            event=RetrieverEvent(nodes=[_node("n-1"), _node("n-2")]),
            thread_context=thread_context,
            user=found_by,
        )
        with patch(f"{RAG_MODULE}.do_order_nodes_by_documents", new=AsyncMock()) as order:
            await RAGAgent().order_nodes_by_documents_step(
                event=RetrieverEvent(nodes=[]),
                t=LocaleHandler("en"),
                agent_config=MagicMock(context_prompt=None),
                displayer=MagicMock(),
                thread_context=thread_context,
                user=read_by,
            )
        return [node.id for node in order.await_args.kwargs["carried_nodes"]]

    @pytest.mark.asyncio
    async def test_a_follow_up_under_the_same_scope_carries_the_chunks(self) -> None:
        assert await self._carried_by_the_steps(self._user(HR_SCOPE), self._user(HR_SCOPE)) == ["n-1", "n-2"]

    @pytest.mark.asyncio
    async def test_a_follow_up_without_the_scope_carries_nothing_a_scoped_turn_found(self) -> None:
        assert await self._carried_by_the_steps(self._user(HR_SCOPE), self._user(None)) == []
