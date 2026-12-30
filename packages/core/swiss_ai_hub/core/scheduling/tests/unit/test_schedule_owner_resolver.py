from contextlib import ExitStack
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from swiss_ai_hub.core.persistence.scheduling.schedule_actor import ScheduleActor
from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_kind import ScheduleKind
from swiss_ai_hub.core.scheduling.schedule_owner_resolver import ScheduleOwnerResolver

_MODULE = "swiss_ai_hub.core.scheduling.schedule_owner_resolver"
_TENANT_ID = "tenant-a"
_SCHEDULE_RULE = "aihub.user.service.schedule"
_AGENT_RULE = "aihub.user.agent.ChatAgent.helper"


def _schedule(
    owner: ScheduleActor | None = ScheduleActor(user_id="owner-1", display_name="Olga"),
    *,
    schedule_id: str = "s-1",
    tenant_id: str = _TENANT_ID,
    agent_id: str = "helper",
    token_scope: list[str] | None = None,
):
    return SimpleNamespace(
        id=schedule_id,
        kind=ScheduleKind.PERSONAL,
        owner=owner,
        tenant_id=tenant_id,
        agent_class="ChatAgent",
        agent_id=agent_id,
        effective_since=datetime(2026, 1, 1, tzinfo=UTC),
        token_scope=token_scope,
    )


async def _resolve(
    *,
    exists: bool = True,
    member: bool = True,
    enabled: bool = True,
    tenant_exists: bool = True,
    role_rules: tuple[str, ...] = (_SCHEDULE_RULE, _AGENT_RULE),
    tenant_rules: tuple[str, ...] = ("aihub.admin.>",),
    schedule=None,
):
    """Resolves with Keycloak, the tenant and the roles' rules faked; the access decision itself stays real."""
    tenant = SimpleNamespace(id=_TENANT_ID, name="Tenant A", access_rules=list(tenant_rules))
    with (
        patch(
            f"{_MODULE}.KeycloakAdminService.find_user_by_id",
            new=AsyncMock(
                return_value=SimpleNamespace(enabled=enabled, email="olga@example.com", username="olga")
                if exists
                else None
            ),
        ),
        patch(f"{_MODULE}.KeycloakAdminService.is_user_member_of_tenant", new=AsyncMock(return_value=member)),
        patch(
            f"{_MODULE}.TenantMetadataEntity.get_metadata_by_tenant_id",
            return_value=tenant if tenant_exists else None,
        ),
        patch(f"{_MODULE}.UserTenantRoleEntity.get_roles_for_user_in_tenant", return_value=["Scheduler"]),
        patch(
            "swiss_ai_hub.core.auth.access.access_checker.RoleEntity.get_access_rules_for_roles",
            return_value=set(role_rules),
        ),
    ):
        return await ScheduleOwnerResolver().resolve(schedule or _schedule())


class TestResolve:
    @pytest.mark.asyncio
    async def test_rebuilds_the_owner_in_the_schedules_tenant(self) -> None:
        owner = await _resolve()

        assert owner.id == "owner-1"
        assert owner.name == "Olga"
        assert owner.email == "olga@example.com"
        assert owner.roles == ["Scheduler"]
        assert owner.acting_within_tenant.id == _TENANT_ID

    @pytest.mark.asyncio
    async def test_never_gives_the_run_the_sysadmin_bypass(self) -> None:
        assert (await _resolve()).is_sys_admin is False

    @pytest.mark.asyncio
    async def test_a_deleted_owner_blocks_the_run_instead_of_failing_it(self) -> None:
        """Keycloak answers a deleted user with a 404 everywhere; the page must say why, not report a failure."""
        assert await _resolve(exists=False) == ScheduleBlockReason.OWNER_DELETED

    @pytest.mark.asyncio
    async def test_an_owner_who_left_the_tenant_blocks_the_run(self) -> None:
        assert await _resolve(member=False) == ScheduleBlockReason.OWNER_LEFT_TENANT

    @pytest.mark.asyncio
    async def test_a_deleted_tenant_blocks_the_run(self) -> None:
        assert await _resolve(tenant_exists=False) == ScheduleBlockReason.OWNER_LEFT_TENANT

    @pytest.mark.asyncio
    async def test_a_disabled_owner_blocks_the_run(self) -> None:
        assert await _resolve(enabled=False) == ScheduleBlockReason.OWNER_DISABLED

    @pytest.mark.asyncio
    async def test_an_owner_without_the_schedule_rule_blocks_the_run(self) -> None:
        assert await _resolve(role_rules=(_AGENT_RULE,)) == ScheduleBlockReason.OWNER_LOST_SCHEDULE_ACCESS

    @pytest.mark.asyncio
    async def test_an_owner_who_lost_the_agent_blocks_the_run(self) -> None:
        assert await _resolve(role_rules=(_SCHEDULE_RULE,)) == ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS

    @pytest.mark.asyncio
    async def test_the_tenant_ceiling_applies_to_the_owner(self) -> None:
        """A rule the owner's role still holds counts for nothing once the tenant no longer grants it."""
        reason = await _resolve(tenant_rules=(_SCHEDULE_RULE,))

        assert reason == ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS

    @pytest.mark.asyncio
    async def test_the_run_keeps_the_scope_its_message_was_saved_under(self) -> None:
        """Keycloak knows nothing of the token that saved the schedule; without the stored scope the run would act
        with everything the owner may use."""
        scope = [_SCHEDULE_RULE, _AGENT_RULE]

        owner = await _resolve(schedule=_schedule(token_scope=scope))

        assert owner.token_scope == scope

    @pytest.mark.asyncio
    async def test_a_schedule_saved_without_a_scope_runs_without_one(self) -> None:
        assert (await _resolve()).token_scope is None

    @pytest.mark.asyncio
    async def test_an_agent_outside_the_stored_scope_blocks_the_run(self) -> None:
        """The owner's roles still grant the agent; the scope it was saved under does not."""
        schedule = _schedule(token_scope=[_SCHEDULE_RULE, "aihub.user.agent.ChatAgent.other"])

        assert await _resolve(schedule=schedule) == ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS

    @pytest.mark.asyncio
    async def test_a_schedule_without_an_owner_is_a_programming_error(self) -> None:
        with pytest.raises(ValueError, match="no owner"):
            await ScheduleOwnerResolver().resolve(_schedule(owner=None))


class _FakeTenantWorld:
    """Keycloak, the tenant and the roles faked for several owners at once, counting the Keycloak calls."""

    def __init__(self, *, agent_rules: tuple[str, ...] = (_AGENT_RULE,)) -> None:
        self.find_user_by_id = AsyncMock(
            side_effect=lambda user_id: SimpleNamespace(enabled=True, email=f"{user_id}@example.com", username=user_id)
        )
        self.is_user_member_of_tenant = AsyncMock(return_value=True)
        self._agent_rules = agent_rules

    def patched(self) -> ExitStack:
        tenant = SimpleNamespace(id=_TENANT_ID, name="Tenant A", access_rules=["aihub.admin.>"])
        stack = ExitStack()
        stack.enter_context(patch(f"{_MODULE}.KeycloakAdminService.find_user_by_id", new=self.find_user_by_id))
        stack.enter_context(
            patch(f"{_MODULE}.KeycloakAdminService.is_user_member_of_tenant", new=self.is_user_member_of_tenant)
        )
        stack.enter_context(patch(f"{_MODULE}.TenantMetadataEntity.get_metadata_by_tenant_id", return_value=tenant))
        stack.enter_context(
            patch(f"{_MODULE}.UserTenantRoleEntity.get_roles_for_user_in_tenant", return_value=["Scheduler"])
        )
        stack.enter_context(
            patch(
                "swiss_ai_hub.core.auth.access.access_checker.RoleEntity.get_access_rules_for_roles",
                return_value={_SCHEDULE_RULE, *self._agent_rules},
            )
        )
        return stack


async def _resolve_all(world: _FakeTenantWorld, schedules: list) -> list:
    """Resolves every schedule with one resolver, as one scheduler tick does."""
    resolver = ScheduleOwnerResolver()
    with world.patched():
        return [await resolver.resolve(schedule) for schedule in schedules]


class TestOneLookupPerOwnerPerTick:
    @pytest.mark.asyncio
    async def test_ten_schedules_of_one_owner_look_the_owner_up_once(self) -> None:
        world = _FakeTenantWorld()

        owners = await _resolve_all(world, [_schedule(schedule_id=f"s-{i}") for i in range(10)])

        assert [owner.id for owner in owners] == ["owner-1"] * 10
        world.find_user_by_id.assert_awaited_once_with("owner-1")
        world.is_user_member_of_tenant.assert_awaited_once_with("owner-1", _TENANT_ID)

    @pytest.mark.asyncio
    async def test_each_owner_is_looked_up_on_their_own(self) -> None:
        world = _FakeTenantWorld()

        await _resolve_all(
            world,
            [
                _schedule(ScheduleActor(user_id="owner-1", display_name="Olga"), schedule_id="s-1"),
                _schedule(ScheduleActor(user_id="owner-2", display_name="Peter"), schedule_id="s-2"),
                _schedule(ScheduleActor(user_id="owner-1", display_name="Olga"), schedule_id="s-3"),
            ],
        )

        assert sorted(call.args[0] for call in world.find_user_by_id.await_args_list) == ["owner-1", "owner-2"]

    @pytest.mark.asyncio
    async def test_one_owner_in_two_tenants_is_looked_up_in_each(self) -> None:
        """Membership and roles belong to the tenant, so one tenant's answer says nothing about the other."""
        world = _FakeTenantWorld()

        await _resolve_all(world, [_schedule(tenant_id="tenant-a"), _schedule(tenant_id="tenant-b")])

        assert [call.args for call in world.is_user_member_of_tenant.await_args_list] == [
            ("owner-1", "tenant-a"),
            ("owner-1", "tenant-b"),
        ]

    @pytest.mark.asyncio
    async def test_the_target_agent_is_still_checked_for_every_schedule(self) -> None:
        """Only the owner is shared: one schedule's agent being allowed must not let another's through."""
        world = _FakeTenantWorld(agent_rules=("aihub.user.agent.ChatAgent.allowed",))

        allowed, refused = await _resolve_all(
            world, [_schedule(schedule_id="s-1", agent_id="allowed"), _schedule(schedule_id="s-2", agent_id="other")]
        )

        assert allowed.id == "owner-1"
        assert refused == ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS
        world.find_user_by_id.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_blocked_owner_blocks_every_schedule_of_theirs_from_one_lookup(self) -> None:
        world = _FakeTenantWorld()
        world.is_user_member_of_tenant.return_value = False

        reasons = await _resolve_all(world, [_schedule(schedule_id="s-1"), _schedule(schedule_id="s-2")])

        assert reasons == [ScheduleBlockReason.OWNER_LEFT_TENANT] * 2
        world.is_user_member_of_tenant.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_keycloak_failure_reaches_every_schedule_of_that_owner_without_a_retry(self) -> None:
        """Retried per schedule, an unreachable Keycloak would cost its timeout once for every schedule of the owner."""
        world = _FakeTenantWorld()
        world.find_user_by_id.side_effect = ConnectionError("Keycloak unreachable")
        resolver = ScheduleOwnerResolver()

        with world.patched():
            for schedule_id in ("s-1", "s-2"):
                with pytest.raises(ConnectionError):
                    await resolver.resolve(_schedule(schedule_id=schedule_id))

        world.find_user_by_id.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_a_new_resolver_looks_the_owner_up_again(self) -> None:
        """Nothing outlives the tick, so access the owner lost since the last one counts at once."""
        world = _FakeTenantWorld()

        await _resolve_all(world, [_schedule()])
        await _resolve_all(world, [_schedule()])

        assert world.find_user_by_id.await_count == 2

    @pytest.mark.asyncio
    async def test_each_run_carries_the_name_its_schedule_was_saved_with(self) -> None:
        world = _FakeTenantWorld()

        first, second = await _resolve_all(
            world,
            [
                _schedule(ScheduleActor(user_id="owner-1", display_name="Olga"), schedule_id="s-1"),
                _schedule(ScheduleActor(user_id="owner-1", display_name="Olga M."), schedule_id="s-2"),
            ],
        )

        assert (first.name, second.name) == ("Olga", "Olga M.")

    @pytest.mark.asyncio
    async def test_one_owners_schedules_each_keep_their_own_scope(self) -> None:
        """The owner is looked up once and shared; a scope written onto the shared owner would reach the next one."""
        world = _FakeTenantWorld()
        scope = [_SCHEDULE_RULE, _AGENT_RULE]

        scoped, unscoped = await _resolve_all(
            world, [_schedule(schedule_id="s-1", token_scope=scope), _schedule(schedule_id="s-2")]
        )

        assert (scoped.token_scope, unscoped.token_scope) == (scope, None)
        world.find_user_by_id.assert_awaited_once()
