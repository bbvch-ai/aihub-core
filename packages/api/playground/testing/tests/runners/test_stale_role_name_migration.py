"""The startup removal of role names that a deletion before the cascade fix left on users."""

import pytest
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity

from swiss_ai_hub.api.runners.lifetime.stale_role_name_migration import StaleRoleNameMigration

pytestmark = pytest.mark.beanie


async def _assign(user_id: str, tenant_id: str, *roles: str) -> None:
    """Inserted directly: the package's autouse mocks answer the entity's own membership methods."""
    await UserTenantRoleEntity(user_id=user_id, tenant_id=tenant_id, roles=list(roles)).insert()


async def _roles_of(user_id: str, tenant_id: str) -> list[str]:
    return (await UserTenantRoleEntity.find_one({"user_id": user_id, "tenant_id": tenant_id})).roles


async def test_a_name_without_a_role_is_removed_and_reported():
    await RoleEntity.create_tenant_role("AIHubUser", "desc", [], "tenant-1")
    await _assign("user-1", "tenant-1", "AIHubUser", "Sales")

    migrated = await StaleRoleNameMigration.run()

    assert await _roles_of("user-1", "tenant-1") == ["AIHubUser"]
    assert migrated == ["user user-1 in tenant tenant-1 (Sales)"]


async def test_a_role_of_the_same_name_in_another_tenant_does_not_keep_the_name():
    """Roles are tenant-scoped, so another tenant's `Sales` must not keep this tenant's stale `Sales`."""
    await RoleEntity.create_tenant_role("Sales", "desc", [], "tenant-2")
    await _assign("user-1", "tenant-1", "Sales")

    await StaleRoleNameMigration.run()

    assert await _roles_of("user-1", "tenant-1") == []


async def test_an_assignment_whose_roles_all_exist_is_left_untouched():
    await RoleEntity.create_tenant_role("AIHubUser", "desc", [], "tenant-1")
    await RoleEntity.create_tenant_role("AIHubAdmin", "desc", [], "tenant-1")
    await _assign("user-1", "tenant-1", "AIHubUser", "AIHubAdmin")

    migrated = await StaleRoleNameMigration.run()

    assert await _roles_of("user-1", "tenant-1") == ["AIHubUser", "AIHubAdmin"]
    assert migrated == []
