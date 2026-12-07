"""Covers who may read the tenant access matrix.

The matrix lists every tenant's access to every resource of the instance, so the per-service admin permission
its neighbours on ``AccessController`` use is not enough: every tenant admin holds it.
"""

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity

from swiss_ai_hub.api.routes.access.access_controller import AccessController
from swiss_ai_hub.api.routes.access.access_matrix_service import MAX_MATRIX_TENANTS, AccessMatrixService
from swiss_ai_hub.api.routes.access.dto.access_matrix_response import AccessMatrixResponse
from swiss_ai_hub.api.routes.access.dto.access_matrix_tenant import AccessMatrixTenant
from swiss_ai_hub.api.runners.api_test_runner import ApiTestRunner

ROUTE = "/api/v1/customer-tenant/access/tenant-matrix"

_REQUESTED: list[list[str] | None] = []
_TENANT_CEILING = ["aihub.admin.agent.>", "aihub.admin.service.>", "aihub.user.memory.>"]


class _AuthHandler(AuthHandler):
    """A tenant admin holding the seeded ``AIHubAdmin`` role, sysadmin or not."""

    def __init__(self, *, is_sys_admin: bool) -> None:
        self._is_sys_admin = is_sys_admin

    async def __call__(self, request: Request) -> UserIdentity:
        return await self.authenticate_token("", request)

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        return UserIdentity(
            id="68b1df1f4fa54f9aeab2e6b7",
            name="Tenant Admin",
            email="tenant-admin@customer.example",
            roles=["AIHubAdmin"],
            acting_within_tenant=TenantIdentity(
                id="customer-tenant", name="Customer Tenant", access_rules=list(_TENANT_CEILING)
            ),
            is_sys_admin=self._is_sys_admin,
        )


@pytest.fixture(autouse=True)
def _stub_roles_and_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(RoleEntity, "get_access_rules_for_roles", lambda roles, tenant_id: {"aihub.admin.>"})

    async def _matrix(runner, t, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        _REQUESTED.append(tenant_ids)
        return AccessMatrixResponse(
            tenants=[AccessMatrixTenant(id="another-tenant", name="Another Tenant")],
            rows=[],
            unavailable_types=[],
            max_tenants=MAX_MATRIX_TENANTS,
        )

    _REQUESTED.clear()

    monkeypatch.setattr(AccessMatrixService, "build_tenant_matrix", _matrix)


def _client(*, is_sys_admin: bool) -> TestClient:
    runner = ApiTestRunner()
    runner.mount(AccessController(auth=_AuthHandler(is_sys_admin=is_sys_admin)).get_tenant_access_matrix())
    return TestClient(runner.create_app())


def test_a_tenant_admin_cannot_read_the_matrix() -> None:
    response = _client(is_sys_admin=False).get(ROUTE)

    assert response.status_code == 403, response.text
    assert "another-tenant" not in response.text


def test_a_sysadmin_reads_the_matrix() -> None:
    response = _client(is_sys_admin=True).get(ROUTE)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tenants"] == [{"id": "another-tenant", "name": "Another Tenant"}]
    assert body["rows"] == []
    assert body["max_tenants"] == MAX_MATRIX_TENANTS
    assert _REQUESTED == [None]


def test_the_selected_tenants_reach_the_service() -> None:
    response = _client(is_sys_admin=True).get(ROUTE, params={"tenant_ids": ["acme", "globex"]})

    assert response.status_code == 200, response.text
    assert _REQUESTED == [["acme", "globex"]]


def test_more_tenants_than_the_limit_are_refused() -> None:
    too_many = [f"tenant-{index}" for index in range(MAX_MATRIX_TENANTS + 1)]

    response = _client(is_sys_admin=True).get(ROUTE, params={"tenant_ids": too_many})

    assert response.status_code == 422, response.text
    assert _REQUESTED == []
