"""A sysadmin's own API token stops at the sysadmin plane; the static superuser token does not.

Runs the real ``TokenAuthHandler`` against a route behind ``sys_admin_user()``, so the token record, the realm-role
lookup and the gate are exercised together. Tenant membership and roles come from the suite's fakes.
"""

import secrets
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from mongoengine import connect, disconnect
from swiss_ai_hub.core.auth.dependencies.token_auth_handler.token_auth_handler import TokenAuthHandler
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.persistence.access.entities.bearer_token import TOKEN_PREFIX, BearerToken
from swiss_ai_hub.core.runners import Runner

from swiss_ai_hub.api.routes.access.access_controller import AccessController
from swiss_ai_hub.api.routes.access.access_matrix_service import MAX_MATRIX_TENANTS, AccessMatrixService
from swiss_ai_hub.api.routes.access.dto.access_matrix_response import AccessMatrixResponse
from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

ROUTE = "/api/v1/customer-tenant/access/tenant-matrix"
SYS_ADMIN_OID = str(ObjectId())


@pytest.fixture(autouse=True)
def _sys_admin_with_stubbed_matrix(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    connect(
        db=AIHubSettings().MONGO_MAIN_DB_NAME,
        host=MongoSettings().CONNECTION_STRING.get_secret_value(),
        uuidRepresentation="standard",
    )
    monkeypatch.setattr(
        KeycloakAdminService, "get_user_realm_roles", AsyncMock(return_value=[SYS_ADMIN_ROLE, "AIHubAccess"])
    )

    async def _matrix(runner: Runner, t: LocaleHandler, tenant_ids: list[str] | None = None) -> AccessMatrixResponse:
        return AccessMatrixResponse(tenants=[], rows=[], unavailable_types=[], max_tenants=MAX_MATRIX_TENANTS)

    monkeypatch.setattr(AccessMatrixService, "build_tenant_matrix", _matrix)
    yield
    disconnect()


@pytest.fixture
def client() -> TestClient:
    runner = ApiTestRunner()
    runner.mount(AccessController(auth=TokenAuthHandler()).get_tenant_access_matrix())
    return TestClient(runner.create_app())


@pytest.fixture
def issued_token() -> Generator[str]:
    token_doc = BearerToken.create_new_token(
        name="script", expiry_date=datetime.now(UTC) + timedelta(hours=1), user_oid=SYS_ADMIN_OID
    )
    try:
        yield token_doc.token
    finally:
        token_doc.delete()


@pytest.fixture
def static_token() -> Generator[str]:
    token_doc = BearerToken.upsert_static_token(
        name="superuser-static-token",
        token_value=f"{TOKEN_PREFIX}{secrets.token_urlsafe(48)}",
        expiry_date=datetime.now(UTC) + timedelta(hours=1),
        user_oid=SYS_ADMIN_OID,
    )
    try:
        yield token_doc.token
    finally:
        token_doc.delete()


def test_a_sys_admins_issued_token_is_refused_on_a_sysadmin_route(client: TestClient, issued_token: str) -> None:
    response = client.get(ROUTE, headers={"Authorization": f"Bearer {issued_token}"})

    assert response.status_code == 403, response.text
    assert "AIHubSysAdmin" in response.json()["detail"]


def test_the_static_superuser_token_still_reaches_a_sysadmin_route(client: TestClient, static_token: str) -> None:
    response = client.get(ROUTE, headers={"Authorization": f"Bearer {static_token}"})

    assert response.status_code == 200, response.text
