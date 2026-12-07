from copy import deepcopy
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock

import pytest
from pymongo.errors import DuplicateKeyError

from swiss_ai_hub.core.persistence.access.access_change_hook import AccessChangeHook
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

pytestmark = pytest.mark.beanie


@pytest.fixture
def persisted_metadata() -> dict[str, Any]:
    return {
        "_id": "existing-tenant",
        "name": "Existing Tenant",
        "description": "Existing metadata",
        "access_rules": ["aihub.admin.>"],
        "lcdm_tenant_id": 5,
        "openwebui_mods_json": '{"version":3,"mods":[]}',
        "created_at": datetime(2024, 1, 2),
        "updated_at": datetime(2025, 3, 4),
        "unmodeled_settings": {"nested": ["preserve"]},
    }


@pytest.fixture
def notified(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    notify = MagicMock()
    monkeypatch.setattr(AccessChangeHook, "notify", notify)
    return notify


async def test_snapshot_preserves_raw_fields_without_sharing_mutable_values(persisted_metadata: dict[str, Any]) -> None:
    await TenantMetadataEntity.get_pymongo_collection().insert_one(deepcopy(persisted_metadata))

    snapshot = await TenantMetadataEntity.snapshot_tenant_metadata("existing-tenant")
    expected = deepcopy(snapshot)
    snapshot_again = await TenantMetadataEntity.snapshot_tenant_metadata("existing-tenant")
    snapshot_again["access_rules"].clear()
    snapshot_again["unmodeled_settings"]["nested"].clear()

    assert snapshot == persisted_metadata
    assert snapshot == expected


async def test_snapshot_of_a_missing_tenant_is_none() -> None:
    assert await TenantMetadataEntity.snapshot_tenant_metadata("missing") is None


async def test_restore_preserves_raw_document_and_notifies_after_insert(
    persisted_metadata: dict[str, Any], notified: MagicMock
) -> None:
    restored = await TenantMetadataEntity.restore_tenant_metadata(persisted_metadata)

    stored = await TenantMetadataEntity.get_pymongo_collection().find_one({"_id": "existing-tenant"})
    assert stored == persisted_metadata
    notified.assert_called_once_with()
    assert restored.id == persisted_metadata["_id"]
    assert restored.created_at == persisted_metadata["created_at"]
    assert restored.updated_at == persisted_metadata["updated_at"]
    assert restored.openwebui_mods_json == persisted_metadata["openwebui_mods_json"]
    assert restored.lcdm_tenant_id == persisted_metadata["lcdm_tenant_id"]
    assert restored.model_extra["unmodeled_settings"] == persisted_metadata["unmodeled_settings"]


async def test_restore_does_not_overwrite_a_concurrent_recreation_or_notify_after_failure(
    persisted_metadata: dict[str, Any], notified: MagicMock
) -> None:
    await TenantMetadataEntity.create_tenant_metadata("existing-tenant", "Recreated")
    notified.reset_mock()

    with pytest.raises(DuplicateKeyError):
        await TenantMetadataEntity.restore_tenant_metadata(persisted_metadata)

    notified.assert_not_called()
    assert (await TenantMetadataEntity.get_metadata_by_tenant_id("existing-tenant")).name == "Recreated"
