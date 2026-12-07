"""Which roles a user receives on first joining a tenant: admin roles for the first member, later-member roles after."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from swiss_ai_hub.core.auth.dependencies.keycloak_auth_handler.keycloak_auth_handler import KeycloakAuthHandler
from swiss_ai_hub.core.infrastructure.api.user_signup_settings import UserSignupSettings
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity

TENANT = "tenant-1"
USER = "user-1"


@pytest.fixture(autouse=True)
def _no_signup_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repo `.env` can reach the process through pymilvus' dotenv loading; the code defaults are under test."""
    monkeypatch.delenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", raising=False)


@pytest.fixture
def existing_members() -> Iterator[MagicMock]:
    with patch.object(UserTenantRoleEntity, "get_user_ids_in_tenant", return_value=["other-user"]) as members:
        yield members


def _tenant(later_member_roles: list[str] | None) -> TenantMetadataEntity:
    return TenantMetadataEntity(id=TENANT, name="T", later_member_roles=later_member_roles)


class TestUserSignupSettings:
    def test_existing_tenants_keep_the_user_role_and_new_tenants_get_the_tenant_user_role(self):
        settings = UserSignupSettings()

        assert settings.REGULAR_USER_ROLES == "AIHubUser"
        assert settings.NEW_TENANT_LATER_MEMBER_ROLES == "AIHubTenantUser"

    def test_a_tenant_without_stored_roles_uses_the_regular_roles(self):
        assert UserSignupSettings().later_member_roles_for(None) == ["AIHubUser"]

    def test_stored_roles_win(self):
        assert UserSignupSettings().later_member_roles_for(["X"]) == ["X"]

    def test_a_new_tenant_stores_the_tenant_user_role(self):
        assert UserSignupSettings().later_member_roles_for_new_tenant(create_default_roles=True) == ["AIHubTenantUser"]

    def test_a_new_tenant_stores_nothing_while_default_roles_are_off(self):
        assert UserSignupSettings().later_member_roles_for_new_tenant(create_default_roles=False) is None

    def test_an_empty_setting_stores_nothing(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", "")

        assert UserSignupSettings().later_member_roles_for_new_tenant(create_default_roles=True) is None


class TestResolveRolesForNewMember:
    @pytest.mark.asyncio
    async def test_the_first_member_of_a_tenant_becomes_its_admin_even_when_it_stores_roles(self):
        with patch.object(UserTenantRoleEntity, "get_user_ids_in_tenant", return_value=[]):
            roles = await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant(["AIHubTenantUser"]))

        assert roles == ["AIHubAdmin", "AIHubUser"]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_later_members_of_a_new_tenant_get_the_roles_it_stored(self):
        roles = await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant(["AIHubTenantUser"]))

        assert roles == ["AIHubTenantUser"]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_later_members_of_an_older_tenant_get_the_regular_roles(self):
        assert await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant(None)) == ["AIHubUser"]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_later_members_of_a_tenant_without_metadata_get_the_regular_roles(self):
        assert await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, None) == ["AIHubUser"]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_a_deployment_can_choose_other_regular_roles_for_older_tenants(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", "AIHubUser,Sales")

        assert await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant(None)) == ["AIHubUser", "Sales"]
        assert await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant(["AIHubTenantUser"])) == [
            "AIHubTenantUser"
        ]

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_a_stored_empty_list_wins(self):
        assert await KeycloakAuthHandler._resolve_roles_for_new_member(TENANT, _tenant([])) == []


class TestEnsureMembershipForTenant:
    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_a_new_member_of_a_new_tenant_is_stored_with_its_roles(self):
        with (
            patch.object(UserTenantRoleEntity, "get_roles_for_user_in_tenant", return_value=[]),
            patch.object(
                TenantMetadataEntity, "get_metadata_by_tenant_id", return_value=_tenant(["AIHubTenantUser"])
            ) as get_metadata,
            patch.object(UserTenantRoleEntity, "create_or_update") as create_or_update,
        ):
            await KeycloakAuthHandler._ensure_membership_for_tenant(USER, TENANT)

        create_or_update.assert_awaited_once_with(user_id=USER, tenant_id=TENANT, roles=["AIHubTenantUser"])
        get_metadata.assert_awaited_once_with(TENANT)

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_a_new_member_of_a_tenant_without_metadata_gets_the_regular_roles(self):
        with (
            patch.object(UserTenantRoleEntity, "get_roles_for_user_in_tenant", return_value=[]),
            patch.object(TenantMetadataEntity, "get_metadata_by_tenant_id", return_value=None),
            patch.object(UserTenantRoleEntity, "create_or_update") as create_or_update,
        ):
            await KeycloakAuthHandler._ensure_membership_for_tenant(USER, TENANT)

        create_or_update.assert_awaited_once_with(user_id=USER, tenant_id=TENANT, roles=["AIHubUser"])

    @pytest.mark.asyncio
    @pytest.mark.usefixtures("existing_members")
    async def test_a_member_who_has_roles_keeps_them(self):
        with (
            patch.object(UserTenantRoleEntity, "get_roles_for_user_in_tenant", return_value=["AIHubUser"]),
            patch.object(TenantMetadataEntity, "get_metadata_by_tenant_id", return_value=_tenant(["AIHubTenantUser"])),
            patch.object(UserTenantRoleEntity, "create_or_update") as create_or_update,
        ):
            await KeycloakAuthHandler._ensure_membership_for_tenant(USER, TENANT)

        create_or_update.assert_not_awaited()
