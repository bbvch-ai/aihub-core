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


def _schedule(owner: ScheduleActor | None = ScheduleActor(user_id="owner-1", display_name="Olga")):
    return SimpleNamespace(
        id="s-1",
        kind=ScheduleKind.PERSONAL,
        owner=owner,
        tenant_id=_TENANT_ID,
        agent_class="ChatAgent",
        agent_id="helper",
        effective_since=datetime(2026, 1, 1, tzinfo=UTC),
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
        patch(f"{_MODULE}.KeycloakAdminService.user_exists", new=AsyncMock(return_value=exists)),
        patch(f"{_MODULE}.KeycloakAdminService.is_user_member_of_tenant", new=AsyncMock(return_value=member)),
        patch(
            f"{_MODULE}.KeycloakAdminService.get_user_by_id",
            new=AsyncMock(return_value=SimpleNamespace(enabled=enabled, email="olga@example.com")),
        ),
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
        return await ScheduleOwnerResolver.resolve(schedule or _schedule())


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
    async def test_a_schedule_without_an_owner_is_a_programming_error(self) -> None:
        with pytest.raises(ValueError, match="no owner"):
            await ScheduleOwnerResolver.resolve(_schedule(owner=None))
