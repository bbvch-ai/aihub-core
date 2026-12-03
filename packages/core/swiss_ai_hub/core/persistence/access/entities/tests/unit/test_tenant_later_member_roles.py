"""Later-member roles are stored only when given, and saving other fields never adds them to an older tenant."""

from collections.abc import Generator
from typing import Any

import pytest
from mongoengine import connect, disconnect

from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity


@pytest.fixture
def mongo_connection() -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    yield
    disconnect()


@pytest.fixture(autouse=True)
def clean_collections(mongo_connection: None) -> Generator[None]:
    TenantMetadataEntity.objects.delete()
    yield
    TenantMetadataEntity.objects.delete()


def _raw(tenant_id: str) -> dict[str, Any]:
    return TenantMetadataEntity._get_collection().find_one({"_id": tenant_id})


class TestLaterMemberRoles:
    def test_a_tenant_created_without_them_stores_no_key(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1")

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").later_member_roles is None
        assert "later_member_roles" not in _raw("t1")

    def test_a_tenant_created_with_them_keeps_them(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", later_member_roles=["AIHubTenantUser"])

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").later_member_roles == ["AIHubTenantUser"]

    def test_saving_other_fields_of_an_older_tenant_adds_no_key(self) -> None:
        TenantMetadataEntity._get_collection().insert_one({"_id": "legacy", "name": "Legacy", "access_rules": []})
        assert TenantMetadataEntity.get_metadata_by_tenant_id("legacy").later_member_roles is None

        TenantMetadataEntity.update_tenant_metadata("legacy", name="L2")
        TenantMetadataEntity.grant_access_rule("legacy", "aihub.admin.x")

        assert TenantMetadataEntity.get_metadata_by_tenant_id("legacy").later_member_roles is None
        assert "later_member_roles" not in _raw("legacy")

    def test_an_update_keeps_the_stored_roles(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "Tenant 1", later_member_roles=["AIHubTenantUser"])

        TenantMetadataEntity.update_tenant_metadata("t1", name="Renamed", description="d")

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").later_member_roles == ["AIHubTenantUser"]

    def test_the_startup_tenant_stores_them_only_when_it_is_created(self) -> None:
        TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", later_member_roles=["AIHubTenantUser"]
        )

        existing = TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", later_member_roles=["AIHubModelUser"]
        )

        assert existing.later_member_roles == ["AIHubTenantUser"]
        assert TenantMetadataEntity.get_metadata_by_tenant_id("startup").later_member_roles == ["AIHubTenantUser"]
