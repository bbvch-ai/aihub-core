from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from beanie.exceptions import DocumentNotFound
from bson import ObjectId
from fastapi import HTTPException
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.messaging.entities.persisted_agent_event_entity import PersistedAgentEventEntity
from swiss_ai_hub.core.persistence.messaging.entities.thread_entity import AgentInstanceRef, ThreadEntity, User
from swiss_ai_hub.core.routes.chat.chat_service import ChatService

from swiss_ai_hub.api.routes.agent.dto.agent_config_dto import AgentConfigDTO
from swiss_ai_hub.api.routes.agent.dto.minimal_agent_instance_dto import MinimalAgentInstanceDTO
from swiss_ai_hub.api.routes.thread.dto.thread_dto import ThreadDTO
from swiss_ai_hub.api.routes.thread.thread_access import ThreadAccess
from swiss_ai_hub.api.routes.thread.thread_service import ThreadService
from swiss_ai_hub.api.routes.user.dto.minimal_user_dto import MinimalUserDTO

MEMBER_ID = "member-user"
OUTSIDER_ID = "outsider-user"
BROAD_USER_RULES = ["aihub.user.>"]
BROAD_TENANT_RULES = ["aihub.admin.>"]
FROM_USER = "swiss_ai_hub.api.routes.thread.thread_access.AccessChecker.from_user"
RUN_STATISTICS = "swiss_ai_hub.api.routes.thread.thread_service.PersistedAgentEventEntity.get_aggregated_run_statistics"


HR_BOT = ("RAGAgent", "hr-bot")
FINANCE_BOT = ("RAGAgent", "finance-bot")
HR_BOT_SCOPE = ["aihub.user.service.thread", "aihub.user.agent.RAGAgent.hr-bot"]


def _user(
    user_id: str, *, tenant_id: str = "tenant-a", is_sys_admin: bool = False, token_scope: list[str] | None = None
) -> UserIdentity:
    return UserIdentity(
        id=user_id,
        name=user_id,
        email=f"{user_id}@example.com",
        roles=["AIHubUser"],
        acting_within_tenant=TenantIdentity(id=tenant_id, name=tenant_id, access_rules=BROAD_TENANT_RULES),
        is_sys_admin=is_sys_admin,
        token_scope=token_scope,
    )


def _agent(agent_class: str, agent_id: str) -> MinimalAgentInstanceDTO:
    return MinimalAgentInstanceDTO(
        agent_class=agent_class,
        agent_id=agent_id,
        agent_config=AgentConfigDTO(agent_id=agent_id, name=agent_id, description=agent_id),
        is_conversational=True,
    )


def _thread(
    *,
    process_class: str | None = None,
    process_id: str | None = None,
    agents: list[tuple[str, str]] | None = None,
) -> ThreadDTO:
    return ThreadDTO(
        id=str(ObjectId()),
        name="chat",
        users=[MinimalUserDTO(id=MEMBER_ID, name="member", email="member@example.com")],
        agents=[_agent(agent_class, agent_id) for agent_class, agent_id in agents or []],
        created_at="2026-10-25T00:00:00",
        process_class=process_class,
        process_id=process_id,
    ).with_stored_agents(list(agents or []))


def _checker(user_rules: list[str], tenant_rules: list[str] = BROAD_TENANT_RULES) -> AccessChecker:
    return AccessChecker(user_rules, tenant_access_rules=tenant_rules)


class TestCanView:
    @pytest.mark.asyncio
    async def test_member_can_view(self):
        with patch(FROM_USER, return_value=_checker([])):
            assert await ThreadAccess.can_view(_thread(), _user(MEMBER_ID))

    @pytest.mark.asyncio
    async def test_non_member_with_broad_rules_cannot_view_a_thread_without_process(self):
        """A missing process must not turn into a `process.None.None` permission that `aihub.user.>` matches."""
        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view(_thread(), _user(OUTSIDER_ID))

    @pytest.mark.asyncio
    async def test_non_member_of_another_tenant_cannot_view_a_thread_without_process(self):
        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view(_thread(), _user(OUTSIDER_ID, tenant_id="tenant-b"))

    @pytest.mark.asyncio
    async def test_sys_admin_can_view_a_thread_without_process(self):
        assert await ThreadAccess.can_view(_thread(), _user(OUTSIDER_ID, is_sys_admin=True))

    @pytest.mark.asyncio
    async def test_non_member_with_access_to_the_process_can_view_its_thread(self):
        thread = _thread(process_class="InvoiceProcess", process_id="p1")
        with patch(FROM_USER, return_value=_checker(["aihub.user.process.InvoiceProcess.p1"])):
            assert await ThreadAccess.can_view(thread, _user(OUTSIDER_ID))

    @pytest.mark.asyncio
    async def test_non_member_without_access_to_the_process_cannot_view_its_thread(self):
        thread = _thread(process_class="InvoiceProcess", process_id="p1")
        with patch(FROM_USER, return_value=_checker(["aihub.user.process.InvoiceProcess.p2"])):
            assert not await ThreadAccess.can_view(thread, _user(OUTSIDER_ID))

    @pytest.mark.asyncio
    async def test_ensure_can_view_answers_403(self):
        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)), pytest.raises(HTTPException) as raised:
            await ThreadAccess.ensure_can_view(_thread(), _user(OUTSIDER_ID))
        assert raised.value.status_code == 403


@pytest.mark.beanie
class TestProcessThreadFromEntity:
    """The access checks read the DTO, so a process thread has to keep its process on the way from the entity.
    Process threads have no members, so without it they would be visible to sysadmins only."""

    @staticmethod
    async def _process_thread() -> ThreadDTO:
        entity = ThreadEntity(
            id=ObjectId(),
            name="Invoice review",
            created_at=datetime.now(UTC),
            users=[],
            agents=[],
            process_class="InvoiceProcess",
            process_id="p1",
            process_walkthrough_id="w1",
        )
        with patch(RUN_STATISTICS, return_value=[]):
            return await ThreadService.thread_response_from_entity(entity, t=None)

    async def test_keeps_the_process_that_generated_the_thread(self):
        thread = await self._process_thread()

        assert (thread.process_class, thread.process_id, thread.process_walkthrough_id) == (
            "InvoiceProcess",
            "p1",
            "w1",
        )

    async def test_a_user_with_access_to_the_process_can_view_its_thread(self):
        thread = await self._process_thread()

        with patch(FROM_USER, return_value=_checker(["aihub.user.process.InvoiceProcess.p1"])):
            assert await ThreadAccess.can_view(thread, _user(OUTSIDER_ID))

    async def test_a_user_without_access_to_the_process_cannot_view_its_thread(self):
        thread = await self._process_thread()

        with patch(FROM_USER, return_value=_checker(["aihub.user.process.InvoiceProcess.p2"])):
            assert not await ThreadAccess.can_view(thread, _user(OUTSIDER_ID))


class TestEnsureCanPost:
    @pytest.mark.asyncio
    async def test_member_can_post(self):
        await ThreadAccess.ensure_can_post(_thread(), _user(MEMBER_ID))

    @pytest.mark.asyncio
    async def test_non_member_with_process_access_cannot_post(self):
        thread = _thread(process_class="InvoiceProcess", process_id="p1")
        with pytest.raises(HTTPException) as raised:
            await ThreadAccess.ensure_can_post(thread, _user(OUTSIDER_ID))
        assert raised.value.status_code == 403


class TestTokenScope:
    """A scoped API token reaches a thread of its owner only when its scope covers every agent in it."""

    @pytest.fixture(autouse=True)
    def speakers(self, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[tuple[str, str]]]:
        """The agents with events per thread, which the scope must cover besides those stored on the thread."""
        by_thread: dict[str, list[tuple[str, str]]] = {}
        monkeypatch.setattr(
            PersistedAgentEventEntity,
            "agents_by_thread",
            classmethod(lambda cls, thread_ids: {t: by_thread[t] for t in thread_ids if t in by_thread}),
        )
        return by_thread

    @pytest.mark.asyncio
    async def test_a_member_token_covering_every_agent_can_view_and_post(self):
        thread = _thread(agents=[HR_BOT])
        user = _user(MEMBER_ID, token_scope=HR_BOT_SCOPE)

        assert await ThreadAccess.can_view(thread, user)
        await ThreadAccess.ensure_can_post(thread, user)

    @pytest.mark.asyncio
    async def test_a_member_token_missing_one_agent_cannot_view(self):
        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view(
                _thread(agents=[HR_BOT, FINANCE_BOT]), _user(MEMBER_ID, token_scope=HR_BOT_SCOPE)
            )

    @pytest.mark.asyncio
    async def test_a_member_token_missing_one_agent_cannot_post(self):
        thread = _thread(agents=[HR_BOT, FINANCE_BOT])

        with pytest.raises(HTTPException) as raised:
            await ThreadAccess.ensure_can_post(thread, _user(MEMBER_ID, token_scope=HR_BOT_SCOPE))

        assert raised.value.status_code == 403
        assert raised.value.detail == ChatService.OUTSIDE_TOKEN_SCOPE_DETAIL

    @pytest.mark.asyncio
    async def test_an_agent_left_out_of_the_thread_dto_still_has_to_be_in_scope(self):
        """The DTO drops agents whose configuration cannot be loaded, such as a deleted one; the scope must not."""
        thread = _thread(agents=[HR_BOT]).with_stored_agents([HR_BOT, FINANCE_BOT])

        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view(thread, _user(MEMBER_ID, token_scope=HR_BOT_SCOPE))

    @pytest.mark.asyncio
    async def test_an_agent_that_spoke_without_being_stored_still_has_to_be_in_scope(self, speakers):
        """A chat that switched agents keeps only its first agent on the thread; the other one's replies are events."""
        thread = _thread(agents=[HR_BOT])
        speakers[thread.id] = [HR_BOT, FINANCE_BOT]
        user = _user(MEMBER_ID, token_scope=HR_BOT_SCOPE)

        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view(thread, user)
        with pytest.raises(HTTPException) as raised:
            await ThreadAccess.ensure_can_post(thread, user)
        assert raised.value.detail == ChatService.OUTSIDE_TOKEN_SCOPE_DETAIL

    @pytest.mark.asyncio
    async def test_a_scope_reaching_every_agent_looks_up_no_events(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(PersistedAgentEventEntity, "agents_by_thread", classmethod(lambda cls, ids: pytest.fail()))

        assert await ThreadAccess.can_view(_thread(agents=[HR_BOT]), _user(MEMBER_ID, token_scope=["aihub.admin.>"]))
        assert await ThreadAccess.can_view(_thread(agents=[HR_BOT]), _user(MEMBER_ID))

    @pytest.mark.asyncio
    async def test_a_member_without_a_token_scope_keeps_every_thread(self):
        assert await ThreadAccess.can_view(_thread(agents=[HR_BOT, FINANCE_BOT]), _user(MEMBER_ID))

    @pytest.mark.asyncio
    async def test_a_full_access_token_keeps_every_thread(self):
        user = _user(MEMBER_ID, token_scope=["aihub.admin.>"])

        assert await ThreadAccess.can_view(_thread(agents=[HR_BOT, FINANCE_BOT]), user)

    @pytest.mark.asyncio
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("scope", "can_view"),
        [([*HR_BOT_SCOPE, "aihub.user.process.InvoiceProcess.p1"], True), (HR_BOT_SCOPE, False)],
        ids=["process-in-scope", "process-outside-scope"],
    )
    async def test_a_member_refused_by_the_scope_falls_back_to_the_process_rule(self, scope: list[str], can_view: bool):
        """A member whose token leaves out an agent of a process thread still reaches it through the process rule,
        as long as the scope holds that rule as well."""
        thread = _thread(process_class="InvoiceProcess", process_id="p1", agents=[HR_BOT, FINANCE_BOT])
        checker = AccessChecker(
            ["aihub.user.process.InvoiceProcess.p1"], tenant_access_rules=BROAD_TENANT_RULES, scope_access_rules=scope
        )

        with patch(FROM_USER, return_value=checker):
            assert await ThreadAccess.can_view(thread, _user(MEMBER_ID, token_scope=scope)) is can_view

    def test_a_thread_dto_built_without_its_stored_agents_fails_closed(self):
        thread = ThreadDTO(id=str(ObjectId()), name="chat", users=[], agents=[], created_at="2026-10-25T00:00:00")

        with pytest.raises(ValueError, match="with_stored_agents"):
            _ = thread.stored_agents

    def test_adding_an_agent_outside_the_scope_is_refused(self):
        with pytest.raises(HTTPException) as raised:
            ThreadAccess.ensure_agents_in_token_scope([FINANCE_BOT], _user(MEMBER_ID, token_scope=HR_BOT_SCOPE))

        assert raised.value.status_code == 403

    @pytest.mark.beanie
    async def test_the_stored_thread_check_applies_the_scope_too(self):
        thread = ThreadEntity(
            id=ObjectId(),
            name="chat",
            created_at=datetime.now(UTC),
            users=[User(user_id=MEMBER_ID)],
            agents=[AgentInstanceRef(agent_class=c, agent_id=i) for c, i in (HR_BOT, FINANCE_BOT)],
        )

        with patch(FROM_USER, return_value=_checker(BROAD_USER_RULES)):
            assert not await ThreadAccess.can_view_entity(thread, _user(MEMBER_ID, token_scope=HR_BOT_SCOPE))
        assert await ThreadAccess.can_view_entity(thread, _user(MEMBER_ID))


class TestGetOrCreateThreadToPostIn:
    AGENT = AgentInstanceRef(agent_class="RAGAgent", agent_id="default")

    @pytest.mark.asyncio
    async def test_existing_thread_of_someone_else_is_refused(self):
        with (
            patch.object(ThreadService, "get_thread_by_id", new=AsyncMock(return_value=_thread())),
            patch.object(ThreadEntity, "create_thread") as create_thread,
            pytest.raises(HTTPException) as raised,
        ):
            await ThreadService.get_or_create_thread_to_post_in(str(ObjectId()), _user(OUTSIDER_ID), self.AGENT, t=None)
        assert raised.value.status_code == 403
        create_thread.assert_not_called()

    @pytest.mark.asyncio
    async def test_unknown_thread_is_started_for_the_caller(self):
        thread_id = str(ObjectId())
        created = _thread()
        with (
            patch.object(ThreadService, "get_thread_by_id", new=AsyncMock(side_effect=[DocumentNotFound(), created])),
            patch.object(ThreadEntity, "create_thread") as create_thread,
        ):
            thread = await ThreadService.get_or_create_thread_to_post_in(
                thread_id, _user(MEMBER_ID), self.AGENT, t=None
            )

        assert thread is created
        assert create_thread.call_args.kwargs["thread_id"] == ObjectId(thread_id)
        assert [user.user_id for user in create_thread.call_args.kwargs["users"]] == [MEMBER_ID]
