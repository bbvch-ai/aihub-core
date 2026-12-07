from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException
from swiss_ai_hub.api import AccessCapabilitiesRequest, AccessMatrixResponse

from swiss_ai_hub.sysadmin_api.routes.access.platform_access_proxy import _MATRIX_TIMEOUT, PlatformAccessProxy

_CLIENT = "swiss_ai_hub.sysadmin_api.routes.access.platform_access_proxy.httpx.AsyncClient"


def _request(headers: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(headers=headers)


def test_forward_headers_keeps_only_auth_and_locale():
    request = _request(
        {
            "authorization": "Bearer abc",
            "lang": "fr",
            "cookie": "session=secret",
            "host": "sysadmin.example",
        }
    )

    assert PlatformAccessProxy._forward_headers(request) == {"authorization": "Bearer abc", "lang": "fr"}


def _mock_client(json_payload: object) -> tuple[AsyncMock, AsyncMock]:
    response = SimpleNamespace(raise_for_status=lambda: None, json=lambda: json_payload)
    client = AsyncMock()
    client.post.return_value = response
    client.get.return_value = response
    context = AsyncMock()
    context.__aenter__.return_value = client
    return context, client


@pytest.mark.asyncio
async def test_fetch_capabilities_forwards_token_body_and_tenant():
    context, client = _mock_client({"groups": []})
    request = _request({"authorization": "Bearer xyz", "lang": "de"})
    body = AccessCapabilitiesRequest(access_rules=["aihub.admin.>"], restrict_to_tenant=False)

    with patch(_CLIENT, return_value=context):
        result = await PlatformAccessProxy.fetch_capabilities("http://api:8000", "default", request, body)

    assert result.groups == []
    client.post.assert_awaited_once()
    _, kwargs = client.post.call_args
    assert client.post.call_args.args[0] == "/api/v1/default/access/capabilities"
    assert kwargs["json"] == body.model_dump()
    assert kwargs["headers"] == {"authorization": "Bearer xyz", "lang": "de"}


@pytest.mark.asyncio
async def test_fetch_presets_proxies_to_main_api():
    payload = [{"rule": "aihub.user.>", "name": "Use everything", "description": "d", "category": "everything"}]
    context, client = _mock_client(payload)
    request = _request({"authorization": "Bearer xyz"})

    with patch(_CLIENT, return_value=context):
        result = await PlatformAccessProxy.fetch_presets("http://api:8000", "active", request)

    assert [preset.rule for preset in result] == ["aihub.user.>"]
    assert client.get.call_args.args[0] == "/api/v1/active/access/presets"


@pytest.mark.asyncio
async def test_fetch_capabilities_passes_through_upstream_status():
    upstream = httpx.Response(403, text="forbidden", request=httpx.Request("POST", "http://api:8000/x"))

    def _raise_403():
        raise httpx.HTTPStatusError("403", request=upstream.request, response=upstream)

    response = SimpleNamespace(raise_for_status=_raise_403, json=lambda: {})
    client = AsyncMock()
    client.post.return_value = response
    context = AsyncMock()
    context.__aenter__.return_value = client
    body = AccessCapabilitiesRequest(access_rules=[], restrict_to_tenant=True)

    with patch(_CLIENT, return_value=context), pytest.raises(HTTPException) as raised:
        await PlatformAccessProxy.fetch_capabilities("http://api:8000", "active", _request({}), body)

    assert raised.value.status_code == 403


@pytest.mark.asyncio
async def test_fetch_presets_maps_network_failure_to_502():
    client = AsyncMock()
    client.get.side_effect = httpx.ConnectError("connection refused")
    context = AsyncMock()
    context.__aenter__.return_value = client

    with patch(_CLIENT, return_value=context), pytest.raises(HTTPException) as raised:
        await PlatformAccessProxy.fetch_presets("http://api:8000", "active", _request({}))

    assert raised.value.status_code == 502


_MATRIX = {
    "tenants": [{"id": "acme", "name": "Acme"}],
    "rows": [
        {
            "key": "service:agent",
            "type": "service",
            "label": "AI Assistants",
            "technical_name": "agent",
            "rule": "aihub.user.service.agent",
            "cells": {"acme": {"level": "user", "rule_level": "user", "closed_gates": []}},
        }
    ],
    "unavailable_types": ["model"],
    "max_tenants": 7,
}


@pytest.mark.asyncio
async def test_fetch_tenant_access_matrix_proxies_to_main_api():
    context, client = _mock_client(_MATRIX)
    request = _request({"authorization": "Bearer xyz", "lang": "de"})

    with patch(_CLIENT, return_value=context):
        result = await PlatformAccessProxy.fetch_tenant_access_matrix("http://api:8000", "active", request, None)

    assert client.get.call_args.args[0] == "/api/v1/active/access/tenant-matrix"
    assert client.get.call_args.kwargs["params"] == []
    assert client.get.call_args.kwargs["headers"] == {"authorization": "Bearer xyz", "lang": "de"}
    assert result == AccessMatrixResponse.model_validate(_MATRIX)


@pytest.mark.asyncio
async def test_fetch_tenant_access_matrix_uses_its_own_timeout():
    context, _ = _mock_client(_MATRIX)

    with patch(_CLIENT, return_value=context) as async_client:
        await PlatformAccessProxy.fetch_tenant_access_matrix("http://api:8000", "active", _request({}), None)

    assert async_client.call_args.kwargs["timeout"] == _MATRIX_TIMEOUT


@pytest.mark.asyncio
async def test_fetch_tenant_access_matrix_forwards_the_selected_tenants():
    context, client = _mock_client(_MATRIX)

    with patch(_CLIENT, return_value=context):
        await PlatformAccessProxy.fetch_tenant_access_matrix("http://api:8000", "active", _request({}), ["a", "b"])

    assert client.get.call_args.kwargs["params"] == [("tenant_ids", "a"), ("tenant_ids", "b")]


def test_a_refused_selection_keeps_the_main_apis_422():
    upstream = httpx.Response(422, text='{"detail":"too many"}', request=httpx.Request("GET", "http://api:8000"))

    error = PlatformAccessProxy._gateway_error(
        httpx.HTTPStatusError("422", request=upstream.request, response=upstream)
    )

    assert error.status_code == 422 and "too many" in error.detail
