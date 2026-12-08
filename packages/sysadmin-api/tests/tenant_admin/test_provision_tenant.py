from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_admin.dto.create_tenant_metadata_request import CreateTenantMetadataRequest
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

SERVICE_PATH = "swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service"
INIT_ROLES_PATH = f"{SERVICE_PATH}.initialize_default_roles_for_tenant"


def _stub_metadata_lookups(monkeypatch: pytest.MonkeyPatch, by_id=None, by_name=None) -> None:
    monkeypatch.setattr(TenantMetadataEntity, "get_metadata_by_tenant_id", lambda tenant_id: by_id)
    monkeypatch.setattr(TenantMetadataEntity, "get_metadata_by_tenant_name", lambda name: by_name)


def _fake_entity() -> MagicMock:
    entity = MagicMock()
    entity.id = "my-tenant"
    entity.name = "My Tenant"
    entity.description = "desc"
    entity.access_rules = []
    entity.lcdm_tenant_id = 5
    entity.created_at = datetime.now(UTC)
    entity.updated_at = datetime.now(UTC)
    return entity


def _make_request(
    lcdm_tenant_id: int | None = None, access_rules: list[str] | None = None
) -> CreateTenantMetadataRequest:
    return CreateTenantMetadataRequest(
        tenant_id="my-tenant",
        name="My Tenant",
        description="desc",
        access_rules=access_rules,
        lcdm_tenant_id=lcdm_tenant_id,
    )


@pytest.mark.asyncio
async def test_provision_new_tenant_creates_group_then_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    """A brand-new tenant: the Keycloak group is created (idempotent) and metadata is created."""
    _stub_metadata_lookups(monkeypatch)  # neither id nor name exists
    create_group = AsyncMock(return_value="kc-group-id")
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", create_group)
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    create_mock = MagicMock(return_value=_fake_entity())
    update_mock = MagicMock()
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    result = await TenantAdminService.provision_tenant(_make_request())

    create_group.assert_awaited_once_with("my-tenant")
    create_mock.assert_called_once()
    update_mock.assert_not_called()
    assert result.id == "my-tenant"


@pytest.mark.asyncio
async def test_provision_existing_tenant_updates_metadata_idempotently(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-running the sync for an already-configured tenant updates metadata instead of failing (upsert)."""
    _stub_metadata_lookups(monkeypatch, by_id=MagicMock(id="my-tenant"), by_name=MagicMock(id="my-tenant"))
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    create_mock = MagicMock()
    update_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    result = await TenantAdminService.provision_tenant(_make_request())

    update_mock.assert_called_once()
    create_mock.assert_not_called()
    assert result.id == "my-tenant"


@pytest.mark.asyncio
async def test_provision_passes_lcdm_tenant_id_through_on_create(monkeypatch: pytest.MonkeyPatch) -> None:
    """The LCDM tenant id from the request is stored on create so it can be read off the AI Hub tenant."""
    _stub_metadata_lookups(monkeypatch)
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    create_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", MagicMock())

    result = await TenantAdminService.provision_tenant(_make_request(lcdm_tenant_id=5))

    assert create_mock.call_args.kwargs["lcdm_tenant_id"] == 5
    assert result.lcdm_tenant_id == 5


@pytest.mark.asyncio
async def test_provision_passes_lcdm_tenant_id_through_on_update(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-syncing an existing tenant transfers the LCDM id via update, not just on first insert."""
    _stub_metadata_lookups(monkeypatch, by_id=MagicMock(id="my-tenant"), by_name=MagicMock(id="my-tenant"))
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    update_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", MagicMock())
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    await TenantAdminService.provision_tenant(_make_request(lcdm_tenant_id=5))

    assert update_mock.call_args.kwargs["lcdm_tenant_id"] == 5


@pytest.mark.asyncio
async def test_provision_new_tenant_stores_the_rules_it_was_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """The service grants no wildcard of its own: a new tenant gets exactly the ceiling it was handed."""
    _stub_metadata_lookups(monkeypatch)
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    create_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", MagicMock())

    await TenantAdminService.provision_tenant(_make_request(access_rules=["aihub.admin.agent.>"]))

    assert create_mock.call_args.kwargs["access_rules"] == ["aihub.admin.agent.>"]


@pytest.mark.asyncio
async def test_provision_existing_tenant_omitted_rules_preserve_ceiling(monkeypatch: pytest.MonkeyPatch) -> None:
    """Re-syncing without rules must NOT touch a ceiling an admin customized — pass None (unchanged)."""
    _stub_metadata_lookups(monkeypatch, by_id=MagicMock(id="my-tenant"), by_name=MagicMock(id="my-tenant"))
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))

    update_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", MagicMock())
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    await TenantAdminService.provision_tenant(_make_request())

    assert update_mock.call_args.kwargs["access_rules"] is None


@pytest.mark.asyncio
async def test_provision_rejects_name_taken_by_other_tenant_before_side_effects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The name belongs to a different tenant id → 409, and no group/side effects run."""
    _stub_metadata_lookups(monkeypatch, by_name=MagicMock(id="other-tenant", name="My Tenant"))
    create_group = AsyncMock()
    roles_mock = AsyncMock()
    superuser_mock = AsyncMock()
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", create_group)
    monkeypatch.setattr(INIT_ROLES_PATH, roles_mock)
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", superuser_mock)

    with pytest.raises(HTTPException) as exc:
        await TenantAdminService.provision_tenant(_make_request())

    assert exc.value.status_code == 409
    create_group.assert_not_awaited()
    roles_mock.assert_not_awaited()
    superuser_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_provision_new_tenant_stores_roles_for_later_members(monkeypatch: pytest.MonkeyPatch) -> None:
    """An LCDM-pushed tenant is new like any other: it stores the roles its later members receive."""
    _stub_metadata_lookups(monkeypatch)
    monkeypatch.delenv("AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES", raising=False)
    monkeypatch.setattr(f"{SERVICE_PATH}.AIHubSettings", lambda: MagicMock(CREATE_DEFAULT_ROLES=True))
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))
    create_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", MagicMock())

    await TenantAdminService.provision_tenant(_make_request())

    assert create_mock.call_args.kwargs["later_member_roles"] == ["AIHubTenantUser"]


@pytest.mark.asyncio
async def test_provision_existing_tenant_leaves_roles_for_later_members_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A re-push of a tenant that already exists must not give an older tenant the roles new tenants store."""
    _stub_metadata_lookups(monkeypatch, by_id=MagicMock(id="my-tenant"), by_name=MagicMock(id="my-tenant"))
    signup_settings = MagicMock()
    monkeypatch.setattr(f"{SERVICE_PATH}.UserSignupSettings", lambda: signup_settings)
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))
    update_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", MagicMock())
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    await TenantAdminService.provision_tenant(_make_request())

    signup_settings.later_member_roles_for_new_tenant.assert_not_called()
    assert "later_member_roles" not in update_mock.call_args.kwargs


@pytest.mark.asyncio
async def test_provision_never_stores_a_default_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """LCDM-pushed tenants get no default assistant, even with Universal Agent in their ceiling: no id, no instance
    rule, no role rule, and the upsert stays (an LCDM re-push must not fail on an existing row)."""
    _stub_metadata_lookups(monkeypatch)
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))
    role_rule = MagicMock()
    monkeypatch.setattr(DefaultTenantAgentGrant, "ensure_role_rule", role_rule)
    create_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "create_tenant_metadata", create_mock)

    await TenantAdminService.provision_tenant(_make_request(access_rules=["aihub.admin.agent.UniversalAgent"]))

    assert create_mock.call_args.kwargs["access_rules"] == ["aihub.admin.agent.UniversalAgent"]
    assert "default_agent_id" not in create_mock.call_args.kwargs
    role_rule.assert_not_called()


@pytest.mark.asyncio
async def test_provision_existing_tenant_touches_no_default_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_metadata_lookups(monkeypatch, by_id=MagicMock(id="my-tenant"), by_name=MagicMock(id="my-tenant"))
    monkeypatch.setattr(KeycloakAdminService, "create_tenant_group", AsyncMock(return_value=None))
    monkeypatch.setattr(INIT_ROLES_PATH, AsyncMock(return_value=None))
    monkeypatch.setattr(KeycloakAdminService, "assign_superuser_to_tenant", AsyncMock(return_value=None))
    role_rule = MagicMock()
    monkeypatch.setattr(DefaultTenantAgentGrant, "ensure_role_rule", role_rule)
    update_mock = MagicMock(return_value=_fake_entity())
    monkeypatch.setattr(TenantMetadataEntity, "update_tenant_metadata", update_mock)

    await TenantAdminService.provision_tenant(_make_request(access_rules=["aihub.admin.agent.UniversalAgent"]))

    assert update_mock.call_args.kwargs["access_rules"] == ["aihub.admin.agent.UniversalAgent"]
    assert "default_agent_id" not in update_mock.call_args.kwargs
    role_rule.assert_not_called()
