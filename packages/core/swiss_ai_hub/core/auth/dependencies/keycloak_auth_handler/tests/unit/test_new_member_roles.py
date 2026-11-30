"""Which roles a user receives on first joining a tenant: admin roles for the first member, signup roles after."""

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from swiss_ai_hub.core.auth.dependencies.keycloak_auth_handler.keycloak_auth_handler import KeycloakAuthHandler
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity

TENANT = "tenant-1"
USER = "user-1"


@pytest.fixture(autouse=True)
def _no_signup_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """The repo `.env` can reach the process through pymilvus' dotenv loading; the code defaults are under test."""
    monkeypatch.delenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", raising=False)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES", raising=False)


@pytest.fixture
def existing_members() -> Iterator[MagicMock]:
    with patch.object(UserTenantRoleEntity, "get_user_ids_in_tenant", return_value=["other-user"]) as members:
        yield members


class TestResolveRolesForNewMember:
    def test_the_first_member_of_a_tenant_becomes_its_admin(self):
        with patch.object(UserTenantRoleEntity, "get_user_ids_in_tenant", return_value=[]):
            assert KeycloakAuthHandler._resolve_roles_for_new_member(TENANT) == ["AIHubAdmin", "AIHubUser"]

    @pytest.mark.usefixtures("existing_members")
    def test_later_members_get_only_the_model_user_role(self):
        assert KeycloakAuthHandler._resolve_roles_for_new_member(TENANT) == ["AIHubModelUser"]

    @pytest.mark.usefixtures("existing_members")
    def test_a_deployment_can_choose_other_signup_roles(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AIHUB_USER_SIGNUP_REGULAR_USER_ROLES", "AIHubUser,Sales")

        assert KeycloakAuthHandler._resolve_roles_for_new_member(TENANT) == ["AIHubUser", "Sales"]


class TestEnsureMembershipForTenant:
    @pytest.mark.usefixtures("existing_members")
    def test_a_new_member_is_stored_with_the_signup_role(self):
        with (
            patch.object(UserTenantRoleEntity, "get_roles_for_user_in_tenant", return_value=[]),
            patch.object(TenantMetadataEntity, "get_metadata_by_tenant_id", return_value=MagicMock()),
            patch.object(UserTenantRoleEntity, "create_or_update") as create_or_update,
        ):
            KeycloakAuthHandler._ensure_membership_for_tenant(USER, TENANT)

        create_or_update.assert_called_once_with(user_id=USER, tenant_id=TENANT, roles=["AIHubModelUser"])

    @pytest.mark.usefixtures("existing_members")
    def test_a_member_who_has_roles_keeps_them(self):
        with (
            patch.object(UserTenantRoleEntity, "get_roles_for_user_in_tenant", return_value=["AIHubUser"]),
            patch.object(TenantMetadataEntity, "get_metadata_by_tenant_id", return_value=MagicMock()),
            patch.object(UserTenantRoleEntity, "create_or_update") as create_or_update,
        ):
            KeycloakAuthHandler._ensure_membership_for_tenant(USER, TENANT)

        create_or_update.assert_not_called()
