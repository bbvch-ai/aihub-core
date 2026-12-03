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
_MATRIX = AccessMatrixResponse(
    tenants=[{"id": "acme", "name": "Acme"}], rows=[], unavailable_types=["model"], max_tenants=7
)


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
    calls: list[tuple[str, list[str] | None]] = []

    async def _fetch(base_url: str, tenant_id: str, request, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        calls.append((tenant_id, tenant_ids))
        return _MATRIX

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    response = client.get(ROUTE)

    assert response.status_code == 200, response.text
    assert response.json() == _MATRIX.model_dump(mode="json")
    assert calls == [("active", None)]


def test_an_unreachable_main_api_is_a_bad_gateway(client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(base_url: str, tenant_id: str, request, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        raise PlatformAccessProxy._gateway_error(httpx.ConnectError("connection refused"))

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    assert client.get(ROUTE).status_code == 502


def test_the_tenant_route_does_not_take_the_matrix_path(client, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(base_url: str, tenant_id: str, request, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        return _MATRIX

    async def _get_tenant(tenant_id: str):  # noqa: ANN202
        raise AssertionError(f"get_tenant answered {tenant_id!r}")

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)
    monkeypatch.setattr(TenantAdminService, "get_tenant", _get_tenant)

    assert client.get(ROUTE).status_code == 200


def test_the_selected_tenants_are_forwarded(client, monkeypatch: pytest.MonkeyPatch) -> None:
    forwarded: list[list[str] | None] = []

    async def _fetch(base_url: str, tenant_id: str, request, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        forwarded.append(tenant_ids)
        return _MATRIX

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    assert client.get(ROUTE, params={"tenant_ids": ["acme", "globex"]}).status_code == 200
    assert forwarded == [["acme", "globex"]]


def test_the_main_apis_refusal_of_too_many_tenants_reaches_the_caller(client, monkeypatch: pytest.MonkeyPatch) -> None:
    upstream = httpx.Response(422, text="too many tenants", request=httpx.Request("GET", "http://api:8000"))

    async def _fetch(base_url: str, tenant_id: str, request, tenant_ids) -> AccessMatrixResponse:  # noqa: ANN001
        raise PlatformAccessProxy._gateway_error(
            httpx.HTTPStatusError("422", request=upstream.request, response=upstream)
        )

    monkeypatch.setattr(PlatformAccessProxy, "fetch_tenant_access_matrix", _fetch)

    assert client.get(ROUTE, params={"tenant_ids": [f"t{index}" for index in range(8)]}).status_code == 422
