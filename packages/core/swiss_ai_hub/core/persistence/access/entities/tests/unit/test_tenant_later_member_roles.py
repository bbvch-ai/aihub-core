"""Later-member roles are stored only when given, and saving other fields never adds them to an older tenant."""

from typing import Any

import pytest

from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

pytestmark = pytest.mark.beanie


async def _raw(tenant_id: str) -> dict[str, Any]:
    return await TenantMetadataEntity.get_pymongo_collection().find_one({"_id": tenant_id})


async def _later_member_roles(tenant_id: str) -> list[str] | None:
    return (await TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id)).later_member_roles


class TestLaterMemberRoles:
    async def test_a_tenant_created_without_them_stores_no_key(self) -> None:
        await TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1")

        assert await _later_member_roles("t1") is None
        assert "later_member_roles" not in await _raw("t1")

    async def test_a_tenant_created_with_them_keeps_them(self) -> None:
        await TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", later_member_roles=["AIHubTenantUser"])

        assert await _later_member_roles("t1") == ["AIHubTenantUser"]

    async def test_saving_other_fields_of_an_older_tenant_adds_no_key(self) -> None:
        await TenantMetadataEntity.get_pymongo_collection().insert_one(
            {"_id": "legacy", "name": "Legacy", "access_rules": []}
        )
        assert await _later_member_roles("legacy") is None

        await TenantMetadataEntity.update_tenant_metadata("legacy", name="L2")
        await TenantMetadataEntity.grant_access_rule("legacy", "aihub.admin.x")

        assert await _later_member_roles("legacy") is None
        assert "later_member_roles" not in await _raw("legacy")

    async def test_an_update_keeps_the_stored_roles(self) -> None:
        await TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", later_member_roles=["AIHubTenantUser"])

        await TenantMetadataEntity.update_tenant_metadata("t1", name="Renamed", description="d")

        assert await _later_member_roles("t1") == ["AIHubTenantUser"]

    async def test_the_startup_tenant_stores_them_only_when_it_is_created(self) -> None:
        await TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", later_member_roles=["AIHubTenantUser"]
        )

        existing = await TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", later_member_roles=["AIHubModelUser"]
        )

        assert existing.later_member_roles == ["AIHubTenantUser"]
        assert await _later_member_roles("startup") == ["AIHubTenantUser"]
