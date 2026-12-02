"""Covers the sysadmin route that serves the tenant access matrix by proxying it to the main API."""

import httpx
import pytest
from fastapi.testclient import TestClient
from swiss_ai_hub.api import AccessMatrixResponse, ApiTestRunner
from swiss_ai_hub.core.testing.auth_utils import TestAuthHandler
from swiss_ai_hub.core.testing.auth_utils.test_identity import fake_user

from swiss_ai_hub.sysadmin_api.routes.access.platform_access_proxy import PlatformAccessProxy
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_controller import TenantAdminController
from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_service import TenantAdminService

ROUTE = "/api/v1/admin/tenants/access-matrix"
_MATRIX = AccessMatrixResponse(tenants=[{"id": "acme", "name": "Acme"}], rows=[], unavailable_types=["model"])


class _SysAdminAuthHandler(TestAuthHandler):
    async def authenticate_token(self, token_str: str, request=None):  # noqa: ANN001, ANN201
        return fake_user(is_sys_admin=True)


@pytest.fixture
def client() -> TestClient:
    runner = ApiTestRunner()
    runner.mount(TenantAdminController(auth=_SysAdminAuthHandler()).get_tenant_access_matrix().get_tenant())
    return TestClient(runner.create_app())


@pytest.fixture(autouse=True)
def _base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(PlatformAccessProxy, "base_url_or_raise", lambda base_url: "http://api:8000")


def test_the_matrix_is_proxied_for_the_acting_tenant(client, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def _fetch(base_url: str, tenant_id: str, request) -> AccessMatrixResponse:  # noqa: ANN001
        calls.append(tenant_id)
        return _MATRIX

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    response = client.get(ROUTE)

    assert response.status_code == 200, response.text
    assert response.json() == _MATRIX.model_dump(mode="json")
    assert calls == ["active"]


def test_an_unreachable_main_api_is_a_bad_gateway(client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(base_url: str, tenant_id: str, request) -> AccessMatrixResponse:  # noqa: ANN001
        raise PlatformAccessProxy._gateway_error(httpx.ConnectError("connection refused"))

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    assert client.get(ROUTE).status_code == 502


def test_the_tenant_route_does_not_take_the_matrix_path(client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(base_url: str, tenant_id: str, request) -> AccessMatrixResponse:  # noqa: ANN001
        return _MATRIX

    async def _get_tenant(tenant_id: str):  # noqa: ANN202
        raise AssertionError(f"get_tenant answered {tenant_id!r}")

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)
    monkeypatch.setattr(TenantAdminService, "get_tenant", _get_tenant)

    assert client.get(ROUTE).status_code == 200
