"""The startup migration that creates this release's new default roles in tenants seeded before it."""

from unittest.mock import Mock, patch

from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.api.runners.lifetime.default_role_definition import DefaultRoleDefinition
from swiss_ai_hub.api.runners.lifetime.initialize_db import (
    _DEFAULT_ROLE_DEFINITIONS,
    create_new_default_roles_in_every_tenant,
)
from swiss_ai_hub.api.runners.lifetime.new_default_roles_migration import NewDefaultRolesMigration

_MODULE = "swiss_ai_hub.api.runners.lifetime.initialize_db"

MODEL_USER = DefaultRoleDefinition(name="AIHubModelUser", description="model", access_rules=["aihub.user.model.>"])
TENANT_USER = DefaultRoleDefinition(name="AIHubTenantUser", description="tenant", access_rules=["aihub.user.agent.>"])


def _tenant(tenant_id: str) -> Mock:
    return Mock(id=tenant_id)


def _run(tenants: list[str], stored: set[tuple[str, str]]) -> tuple[list[str], Mock]:
    """Runs the migration over ``tenants`` holding the ``(tenant, role)`` pairs in ``stored``."""
    with (
        patch.object(TenantMetadataEntity, "objects", return_value=[_tenant(tenant) for tenant in tenants]),
        patch.object(RoleEntity, "tenant_role_exists", side_effect=lambda name, tenant: (tenant, name) in stored),
        patch.object(RoleEntity, "create_tenant_role") as create_tenant_role,
    ):
        created = NewDefaultRolesMigration.run([MODEL_USER, TENANT_USER])
    return created, create_tenant_role


class TestNewDefaultRolesMigration:
    def test_creates_only_the_roles_each_tenant_lacks(self):
        created, create_tenant_role = _run(["t1", "t2"], stored={("t1", "AIHubModelUser")})

        assert created == ["role AIHubTenantUser (t1)", "role AIHubModelUser (t2)", "role AIHubTenantUser (t2)"]
        create_tenant_role.assert_any_call(
            name="AIHubTenantUser", description="tenant", access_rules=["aihub.user.agent.>"], tenant_id="t1"
        )
        assert create_tenant_role.call_count == 3

    def test_never_writes_a_role_that_exists_under_the_name(self):
        """A stored role, with whatever rules an admin gave it, is left exactly as it is."""
        created, create_tenant_role = _run(["t1"], stored={("t1", "AIHubModelUser"), ("t1", "AIHubTenantUser")})

        assert created == []
        create_tenant_role.assert_not_called()

    def test_does_nothing_without_tenants(self):
        created, create_tenant_role = _run([], stored=set())

        assert created == []
        create_tenant_role.assert_not_called()


class TestCreateNewDefaultRolesInEveryTenant:
    def test_is_skipped_when_default_roles_are_turned_off(self):
        with (
            patch(f"{_MODULE}.AIHubSettings", return_value=Mock(CREATE_DEFAULT_ROLES=False)),
            patch.object(NewDefaultRolesMigration, "run") as run,
        ):
            create_new_default_roles_in_every_tenant()

        run.assert_not_called()

    def test_passes_exactly_the_two_new_definitions_in_order(self):
        with (
            patch(f"{_MODULE}.AIHubSettings", return_value=Mock(CREATE_DEFAULT_ROLES=True)),
            patch.object(NewDefaultRolesMigration, "run", return_value=[]) as run,
        ):
            create_new_default_roles_in_every_tenant()

        expected = [
            definition
            for definition in _DEFAULT_ROLE_DEFINITIONS
            if definition.name in {"AIHubModelUser", "AIHubTenantUser"}
        ]
        assert [definition.name for definition in expected] == ["AIHubModelUser", "AIHubTenantUser"]
        run.assert_called_once_with(expected)
