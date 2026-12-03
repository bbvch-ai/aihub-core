"""Startup refuses to run when a signup role the startup tenant hands out does not exist there."""

from unittest.mock import Mock, patch

import pytest
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.initialize_db import _validate_signup_roles


@pytest.fixture(autouse=True)
def _no_signup_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repo `.env` can reach the process through pymilvus' dotenv loading; the code defaults are under test."""
    monkeypatch.delenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", raising=False)


async def _validate(existing_roles: list[str], stored_later_member_roles: list[str] | None = None) -> None:
    def existing(role_names: list[str], tenant_id: str) -> list[str]:
        assert tenant_id == "startup"
        return [name for name in role_names if name in existing_roles]

    startup_tenant = Mock(id="startup", later_member_roles=stored_later_member_roles)
    with (
        patch.object(TenantMetadataEntity, "get_startup_tenant_metadata", return_value=startup_tenant),
        patch.object(RoleEntity, "filter_existing_roles", side_effect=existing),
    ):
        await _validate_signup_roles()


class TestAnOlderStartupTenant:
    @pytest.mark.asyncio
    async def test_passes_when_the_admin_and_regular_roles_exist(self):
        await _validate(["AIHubAdmin", "AIHubUser"])

    @pytest.mark.asyncio
    async def test_names_the_missing_regular_role_and_its_setting(self):
        with pytest.raises(RuntimeError, match=r"AIHubUser.*AIHUB_USER_SIGNUP_REGULAR_USER_ROLES"):
            await _validate(["AIHubAdmin"])


class TestAStartupTenantThatStoredItsRoles:
    @pytest.mark.asyncio
    async def test_passes_when_the_stored_roles_exist(self):
        await _validate(["AIHubAdmin", "AIHubUser", "AIHubTenantUser"], ["AIHubTenantUser"])

    @pytest.mark.asyncio
    async def test_names_the_missing_stored_role(self):
        with pytest.raises(RuntimeError, match=r"AIHubTenantUser.*stored for later members"):
            await _validate(["AIHubAdmin", "AIHubUser"], ["AIHubTenantUser"])

    @pytest.mark.asyncio
    async def test_does_not_check_the_regular_roles(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", "Sales")

        await _validate(["AIHubAdmin", "AIHubUser", "AIHubTenantUser"], ["AIHubTenantUser"])
