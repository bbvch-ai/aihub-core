"""Coverage for the sysadmin-via-realm-role path in ``TokenAuthHandler``.

Only the static superuser token, which internal services call the API with, derives ``is_sys_admin`` from its
owner's ``AIHubSysAdmin`` realm role (ADR ``2026_04_14_superuser_via_keycloak_realm_role``). A token a user issued
never carries the sysadmin bypass, even when its owner holds the role (ADR
``2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass``). Likewise only a user-issued token carries a scope
(ADR ``2026_12_14_api_token_scope_as_third_access_ceiling``).
"""

import secrets
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from mongoengine import connect, disconnect

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.token_auth_handler.token_auth_handler import TokenAuthHandler
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.api.startup_tenant_settings import StartupTenantSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.bearer_token import TOKEN_PREFIX, BearerToken
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.testing.auth_utils.user_mocks import register_fake_keycloak_user

pytestmark = pytest.mark.usefixtures("mongo_connection")


@pytest.fixture
def mongo_connection() -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
    )
    TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
        tenant_id=StartupTenantSettings().ID,
        name=StartupTenantSettings().NAME,
        description="Startup tenant for testing",
        access_rules=["aihub.admin.>"],
    )
    yield
    disconnect()


@pytest.fixture
def token_owner() -> Generator[str]:
    """A fake Keycloak user who is a member of the default tenant.

    The fake Keycloak admin derives group membership from ``UserTenantRoleEntity`` rows, so the association is what
    makes ``_resolve_active_tenant`` succeed in ``build_identity``.
    """
    user_oid = str(ObjectId())
    register_fake_keycloak_user(user_id=user_oid, name="Token Holder", email="holder@example.com")
    association = UserTenantRoleEntity.create_or_update(
        user_id=user_oid,
        tenant_id=StartupTenantSettings().ID,
        roles=["AIHubUser"],
        validate_roles=False,
    )
    try:
        yield user_oid
    finally:
        association.delete()


@pytest.fixture
def static_token(token_owner: str) -> Generator[str]:
    """The owner's static token, materialized the way the API seeds ``SUPERUSER_TOKEN`` at startup."""
    token_doc = BearerToken.upsert_static_token(
        name="superuser-static-token",
        token_value=f"{TOKEN_PREFIX}{secrets.token_urlsafe(48)}",
        expiry_date=datetime.now(UTC) + timedelta(hours=1),
        user_oid=token_owner,
    )
    try:
        yield token_doc.token
    finally:
        token_doc.delete()


@pytest.fixture
def issued_token(token_owner: str) -> Generator[str]:
    """A token the owner issued for a script through the token endpoints."""
    token_doc = BearerToken.create_new_token(
        name="sysadmin-test-token",
        expiry_date=datetime.now(UTC) + timedelta(hours=1),
        user_oid=token_owner,
    )
    try:
        yield token_doc.token
    finally:
        token_doc.delete()


@pytest.mark.asyncio
async def test_static_token_of_a_sys_admin_is_marked_sys_admin(
    monkeypatch: pytest.MonkeyPatch, static_token: str, token_owner: str
) -> None:
    """Internal services rely on this: the static token reaches the sysadmin plane exactly when its Keycloak user
    holds the sysadmin realm role, not by virtue of the token itself."""
    monkeypatch.setattr(
        KeycloakAdminService,
        "get_user_realm_roles",
        AsyncMock(return_value=[SYS_ADMIN_ROLE, "AIHubUser"]),
    )

    identity = await TokenAuthHandler().authenticate_token(static_token)

    assert identity.id == token_owner
    assert identity.is_sys_admin is True


@pytest.mark.asyncio
async def test_static_token_without_sys_admin_realm_role_is_not_sys_admin(
    monkeypatch: pytest.MonkeyPatch, static_token: str
) -> None:
    monkeypatch.setattr(
        KeycloakAdminService,
        "get_user_realm_roles",
        AsyncMock(return_value=["AIHubUser", "AIHubAgentAdmin"]),
    )

    identity = await TokenAuthHandler().authenticate_token(static_token)

    assert identity.is_sys_admin is False


@pytest.mark.asyncio
async def test_static_token_with_empty_realm_roles_is_not_sys_admin(
    monkeypatch: pytest.MonkeyPatch, static_token: str
) -> None:
    monkeypatch.setattr(KeycloakAdminService, "get_user_realm_roles", AsyncMock(return_value=[]))

    identity = await TokenAuthHandler().authenticate_token(static_token)

    assert identity.is_sys_admin is False


@pytest.mark.asyncio
async def test_sys_admin_flag_reflects_only_the_specific_sys_admin_realm_role(
    monkeypatch: pytest.MonkeyPatch, static_token: str
) -> None:
    """Guardrail: a realm role whose name merely *contains* ``AIHubSysAdmin`` must not
    be accepted as the sysadmin role. The check is strict equality against
    ``SYS_ADMIN_ROLE``, not a substring match."""
    monkeypatch.setattr(
        KeycloakAdminService,
        "get_user_realm_roles",
        AsyncMock(return_value=["AIHubSysAdmin-readonly", "NotAIHubSysAdmin", "aihubsysadmin"]),
    )

    identity = await TokenAuthHandler().authenticate_token(static_token)

    assert identity.is_sys_admin is False


@pytest.mark.asyncio
async def test_issued_token_of_a_sys_admin_is_not_sys_admin(
    monkeypatch: pytest.MonkeyPatch, issued_token: str, token_owner: str
) -> None:
    """A sysadmin's own token is held to their tenant roles, so Keycloak is not even asked for their realm roles."""
    realm_roles = AsyncMock(return_value=[SYS_ADMIN_ROLE, "AIHubUser"])
    monkeypatch.setattr(KeycloakAdminService, "get_user_realm_roles", realm_roles)

    identity = await TokenAuthHandler().authenticate_token(issued_token)

    assert identity.id == token_owner
    assert identity.is_sys_admin is False
    assert identity.acting_within_tenant.id == StartupTenantSettings().ID
    assert identity.roles == ["AIHubUser"]
    realm_roles.assert_not_awaited()


HR_BOT_SCOPE = ["aihub.user.service.agent", "aihub.user.agent.RAGAgent.hr-bot"]


@pytest.mark.asyncio
async def test_an_issued_token_carries_the_scope_on_its_row(token_owner: str) -> None:
    token_doc = BearerToken.create_new_token(
        name="scoped", expiry_date=datetime.now(UTC) + timedelta(hours=1), user_oid=token_owner, scope=HR_BOT_SCOPE
    )
    try:
        identity = await TokenAuthHandler().authenticate_token(token_doc.token)
    finally:
        token_doc.delete()

    assert identity.token_scope == HR_BOT_SCOPE


@pytest.mark.asyncio
async def test_an_issued_token_created_without_a_scope_carries_none(issued_token: str) -> None:
    """Its row holds the full-access rule; the identity holds no scope, so its runs look exactly like a login's."""
    identity = await TokenAuthHandler().authenticate_token(issued_token)

    assert identity.token_scope is None


@pytest.mark.asyncio
async def test_a_scope_holding_the_full_access_rule_among_others_carries_none(token_owner: str) -> None:
    token_doc = BearerToken.create_new_token(
        name="full",
        expiry_date=datetime.now(UTC) + timedelta(hours=1),
        user_oid=token_owner,
        scope=[*HR_BOT_SCOPE, AccessChecker.FULL_ACCESS_RULE],
    )
    try:
        identity = await TokenAuthHandler().authenticate_token(token_doc.token)
    finally:
        token_doc.delete()

    assert identity.token_scope is None


@pytest.mark.asyncio
async def test_the_static_token_carries_no_scope_even_with_one_on_its_row(
    monkeypatch: pytest.MonkeyPatch, static_token: str
) -> None:
    """Internal services call with it and must keep its reach whatever its row holds."""
    monkeypatch.setattr(KeycloakAdminService, "get_user_realm_roles", AsyncMock(return_value=[]))
    BearerToken.objects(token=static_token).update(set__scope=HR_BOT_SCOPE)

    identity = await TokenAuthHandler().authenticate_token(static_token)

    assert identity.token_scope is None
