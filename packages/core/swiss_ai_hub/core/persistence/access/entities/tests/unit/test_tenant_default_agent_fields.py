"""The default assistant fields: insert-only creation with an id, the pending list, the signal-free marker."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from mongoengine import NotUniqueError, connect, disconnect, signals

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


class TestCreation:
    def test_a_default_agent_id_is_stored(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", default_agent_id="general-assistant-0123456789ab")

        stored = TenantMetadataEntity.get_metadata_by_tenant_id("t1")
        assert stored.default_agent_id == "general-assistant-0123456789ab"
        assert stored.default_agent_created_at is None

    def test_a_second_create_with_a_default_agent_id_raises_instead_of_replacing(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", default_agent_id="general-assistant-aaaaaaaaaaaa")

        with pytest.raises(NotUniqueError):
            TenantMetadataEntity.create_tenant_metadata(
                "t1", "T1 again", default_agent_id="general-assistant-bbbbbbbbbbbb"
            )

        stored = TenantMetadataEntity.get_metadata_by_tenant_id("t1")
        assert stored.default_agent_id == "general-assistant-aaaaaaaaaaaa"
        assert stored.name == "T1"

    def test_a_create_without_a_default_agent_id_still_replaces(self) -> None:
        """The LCDM provisioning push re-sends a tenant it already created and relies on the upsert."""
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", description="first")

        TenantMetadataEntity.create_tenant_metadata("t1", "T1", description="second")

        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").description == "second"

    def test_a_tenant_without_a_default_agent_stores_neither_field(self) -> None:
        """LCDM-provisioned tenants keep the document shape they had before the default assistant existed."""
        unsaved = TenantMetadataEntity(id="t1", name="T1", access_rules=[])
        TenantMetadataEntity.create_tenant_metadata("t1", "T1")

        stored = TenantMetadataEntity._get_collection().find_one({"_id": "t1"})
        for document in (unsaved.to_mongo(), stored):
            assert "default_agent_id" not in document
            assert "default_agent_created_at" not in document

    def test_ensure_startup_returns_the_stored_row_and_its_default_agent_id(self) -> None:
        TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", default_agent_id="general-assistant-aaaaaaaaaaaa"
        )

        existing = TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", default_agent_id="general-assistant-bbbbbbbbbbbb"
        )

        assert existing.default_agent_id == "general-assistant-aaaaaaaaaaaa"

    def test_a_racing_startup_create_returns_the_winners_row(self, monkeypatch: pytest.MonkeyPatch) -> None:
        TenantMetadataEntity.create_tenant_metadata(
            "startup", "Startup", default_agent_id="general-assistant-aaaaaaaaaaaa"
        )
        lookups = iter([None])
        original = TenantMetadataEntity.get_metadata_by_tenant_id.__func__

        def first_misses(cls: type[TenantMetadataEntity], tenant_id: str) -> TenantMetadataEntity | None:
            return next(lookups, original(cls, tenant_id))

        monkeypatch.setattr(TenantMetadataEntity, "get_metadata_by_tenant_id", classmethod(first_misses))

        existing = TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
            "startup", "Startup", default_agent_id="general-assistant-bbbbbbbbbbbb"
        )

        assert existing.default_agent_id == "general-assistant-aaaaaaaaaaaa"


class TestAwaiting:
    def test_only_tenants_with_an_id_and_no_timestamp_are_awaiting(self) -> None:
        TenantMetadataEntity.create_tenant_metadata(
            "pending", "Pending", default_agent_id="general-assistant-aaaaaaaaaaaa"
        )
        TenantMetadataEntity.create_tenant_metadata("done", "Done", default_agent_id="general-assistant-bbbbbbbbbbbb")
        TenantMetadataEntity.mark_default_agent_created("done")
        TenantMetadataEntity.create_tenant_metadata("none", "None")

        awaiting = TenantMetadataEntity.get_tenants_awaiting_default_agent()

        assert [(tenant.id, tenant.default_agent_id) for tenant in awaiting] == [
            ("pending", "general-assistant-aaaaaaaaaaaa")
        ]

    def test_the_marker_is_set_once_and_fires_no_save_signal(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("t1", "T1", default_agent_id="general-assistant-aaaaaaaaaaaa")
        receiver = MagicMock()
        signals.post_save.connect(receiver, sender=TenantMetadataEntity)
        try:
            assert TenantMetadataEntity.mark_default_agent_created("t1") is True
            assert TenantMetadataEntity.mark_default_agent_created("t1") is False
        finally:
            signals.post_save.disconnect(receiver, sender=TenantMetadataEntity)

        receiver.assert_not_called()
        assert TenantMetadataEntity.get_metadata_by_tenant_id("t1").default_agent_created_at is not None

    def test_marking_a_deleted_tenant_does_nothing(self) -> None:
        assert TenantMetadataEntity.mark_default_agent_created("gone") is False
        assert TenantMetadataEntity.objects.count() == 0

    def test_pairs_name_every_tenant_with_a_default_agent_id(self) -> None:
        TenantMetadataEntity.create_tenant_metadata("a", "A", default_agent_id="general-assistant-aaaaaaaaaaaa")
        TenantMetadataEntity.create_tenant_metadata("b", "B", default_agent_id="general-assistant-bbbbbbbbbbbb")
        TenantMetadataEntity.mark_default_agent_created("b")
        TenantMetadataEntity.create_tenant_metadata("c", "C")

        assert TenantMetadataEntity.get_default_agent_pairs() == {
            ("a", "general-assistant-aaaaaaaaaaaa"),
            ("b", "general-assistant-bbbbbbbbbbbb"),
        }


def test_a_deletion_snapshot_restores_the_default_agent_fields() -> None:
    TenantMetadataEntity.create_tenant_metadata("t1", "T1", default_agent_id="general-assistant-aaaaaaaaaaaa")
    TenantMetadataEntity.mark_default_agent_created("t1")
    snapshot = TenantMetadataEntity.snapshot_tenant_metadata("t1")
    TenantMetadataEntity.delete_tenant_metadata("t1")

    TenantMetadataEntity.restore_tenant_metadata(snapshot)

    restored = TenantMetadataEntity.get_metadata_by_tenant_id("t1")
    assert restored.default_agent_id == "general-assistant-aaaaaaaaaaaa"
    assert restored.default_agent_created_at is not None
