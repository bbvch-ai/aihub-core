"""Only a startup tenant created now stores roles for its later members; one that already exists stays as it is."""

from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from mongoengine import connect, disconnect, signals
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.infrastructure import UserSignupSettings
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.api.startup_tenant_settings import StartupTenantSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.initialize_db import _DEFAULT_ROLE_DEFINITIONS, initialize_startup_tenant

_MODULE = "swiss_ai_hub.api.runners.lifetime.initialize_db"
STARTUP = "startup"


@pytest.fixture(autouse=True)
def _no_signup_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repo `.env` can reach the process through pymilvus' dotenv loading; the code defaults are under test."""
    monkeypatch.delenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", raising=False)


@contextmanager
def _startup(*, create_default_roles: bool = True, startup_id: str = STARTUP) -> Iterator[None]:
    """Patches Keycloak, role seeding and the startup tenant settings around `initialize_startup_tenant`."""
    startup_settings = Mock(ID=startup_id, NAME="Startup", DESCRIPTION="", access_rules_list=["aihub.admin.>"])
    with (
        patch(f"{_MODULE}.StartupTenantSettings", return_value=startup_settings),
        patch(f"{_MODULE}.AIHubSettings", return_value=Mock(CREATE_DEFAULT_ROLES=create_default_roles)),
        patch(f"{_MODULE}.initialize_default_roles_for_tenant", new=AsyncMock()),
        patch.object(KeycloakAdminService, "create_tenant_group", new=AsyncMock()),
        patch.object(KeycloakAdminService, "get_all_users", new=AsyncMock(return_value=[])),
        patch.object(KeycloakAdminService, "assign_superuser_to_tenant", new=AsyncMock()),
        patch.object(DefaultTenantAgentGrant, "ensure_role_rule"),
    ):
        yield


def test_new_tenants_store_only_seeded_roles_by_default():
    seeded = {definition.name for definition in _DEFAULT_ROLE_DEFINITIONS}

    assert set(UserSignupSettings().new_tenant_later_member_roles_list) <= seeded


class TestFirstBoot:
    @pytest.mark.parametrize(
        ("create_default_roles", "expected"),
        [(True, ["AIHubTenantUser"]), (False, None)],
    )
    @pytest.mark.asyncio
    async def test_the_startup_tenant_stores_the_new_tenant_roles(
        self, create_default_roles: bool, expected: list[str] | None
    ):
        with (
            _startup(create_default_roles=create_default_roles),
            patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=None),
            patch.object(
                TenantMetadataEntity,
                "ensure_startup_tenant_metadata_exists",
                new=MagicMock(return_value=Mock(id=STARTUP, name="Startup")),
            ) as ensure_exists,
        ):
            await initialize_startup_tenant()

        assert ensure_exists.call_args.kwargs["later_member_roles"] == expected


class TestAnInvalidNewTenantSetting:
    @pytest.mark.asyncio
    async def test_stops_the_first_boot_before_the_startup_tenant_stores_it(self, monkeypatch: pytest.MonkeyPatch):
        """Once stored, a wrong role name could only be removed from the startup tenant by a database edit."""
        monkeypatch.setenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", "Sales")

        with (
            _startup(),
            patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=None),
            patch.object(TenantMetadataEntity, "ensure_startup_tenant_metadata_exists") as ensure_exists,
            pytest.raises(RuntimeError, match=r"AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES.*\['Sales'\]"),
        ):
            await initialize_startup_tenant()

        ensure_exists.assert_not_called()

    @pytest.mark.asyncio
    async def test_the_retired_model_user_role_stops_the_first_boot(self, monkeypatch: pytest.MonkeyPatch):
        """AIHubModelUser is no longer seeded, so a deployment still naming it must change the setting first."""
        monkeypatch.setenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", "AIHubModelUser")

        with (
            _startup(),
            patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=None),
            patch.object(TenantMetadataEntity, "ensure_startup_tenant_metadata_exists") as ensure_exists,
            pytest.raises(RuntimeError, match=r"\['AIHubModelUser'\]"),
        ):
            await initialize_startup_tenant()

        ensure_exists.assert_not_called()

    @pytest.mark.asyncio
    async def test_is_not_checked_while_default_roles_are_off(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", "Sales")

        with (
            _startup(create_default_roles=False),
            patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=None),
            patch.object(
                TenantMetadataEntity,
                "ensure_startup_tenant_metadata_exists",
                new=MagicMock(return_value=Mock(id=STARTUP, name="Startup")),
            ) as ensure_exists,
        ):
            await initialize_startup_tenant()

        assert ensure_exists.call_args.kwargs["later_member_roles"] is None


@pytest.fixture
def mongo_connection() -> Iterator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    yield
    disconnect()


@pytest.fixture
def clean_tenants(mongo_connection: None) -> Iterator[None]:
    # Muted because an earlier test in the suite may have started the API lifespan, which connects the access hook.
    with signals.post_save.muted(), signals.post_delete.muted():
        TenantMetadataEntity.objects.delete()
        yield
        TenantMetadataEntity.objects.delete()


class TestAnUpgradedStartupTenant:
    @pytest.mark.usefixtures("clean_tenants")
    @pytest.mark.asyncio
    async def test_keeps_no_stored_roles(self):
        """The startup tenant is looked up by the real `StartupTenantSettings().ID`, so the row must carry it."""
        startup_id = StartupTenantSettings().ID
        collection = TenantMetadataEntity._get_collection()
        collection.insert_one({"_id": startup_id, "name": "Startup", "access_rules": ["aihub.admin.>"]})

        with _startup(startup_id=startup_id):
            await initialize_startup_tenant()

        assert collection.count_documents({}) == 1
        assert "later_member_roles" not in collection.find_one({"_id": startup_id})
