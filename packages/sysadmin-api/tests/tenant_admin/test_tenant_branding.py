from collections.abc import Generator
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from keycloak import KeycloakGetError
from mongoengine import connect, disconnect
from swiss_ai_hub.core.auth import KeycloakAdminService, UserIdentity
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.persistence import BrandingImageEntity, TenantBrandingEntity, TenantMetadataEntity

from swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.tenant_branding_admin_controller import (
    TenantBrandingAdminController,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
ICO = b"\x00\x00\x01\x00" + b"\x00" * 16
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
ADMIN = {"x-test-role": "sysadmin"}


@pytest.fixture
def tenants() -> Generator[SimpleNamespace]:
    """Throwaway tenants, so the dev database's own tenants and branding are never touched."""
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    suffix = uuid4().hex
    ids = SimpleNamespace(active=f"branding-active-{suffix}", orphaned=f"branding-orphaned-{suffix}")
    for tenant_id in vars(ids).values():
        TenantMetadataEntity(id=tenant_id, name=tenant_id).save()
    yield ids
    for tenant_id in vars(ids).values():
        TenantBrandingEntity.delete_for_tenant(tenant_id)
        TenantMetadataEntity.objects(id=tenant_id).delete()
    disconnect()


@pytest.fixture
def client(tenants) -> Generator[TestClient]:
    async def authenticate(request: Request) -> UserIdentity:
        role = request.headers.get("x-test-role")
        if not role:
            raise HTTPException(status_code=401)
        return UserIdentity(
            id="test-user",
            name="Test",
            email="test@example.com",
            roles=[role],
            is_sys_admin=role == "sysadmin",
            acting_within_tenant={"id": tenants.active, "name": "active", "access_rules": ["aihub.admin.>"]},
        )

    async def tenant_group(tenant_id):
        if tenant_id == tenants.orphaned:
            raise KeycloakGetError("Missing group", response_code=404)
        return SimpleNamespace(name=tenant_id)

    app = FastAPI()
    (
        TenantBrandingAdminController(auth=authenticate)
        .get_tenant_branding()
        .update_tenant_branding()
        .upload_tenant_branding_image()
        .delete_tenant_branding_image()
        .mount(app, SimpleNamespace())
    )
    with (
        patch.object(
            TenantMetadataEntity,
            "get_metadata_by_tenant_id",
            side_effect=lambda tenant_id: TenantMetadataEntity.objects(id=tenant_id).first(),
        ),
        patch.object(KeycloakAdminService, "get_tenant_group", side_effect=tenant_group),
        TestClient(app) as test_client,
    ):
        yield test_client


def _upload(client: TestClient, tenant_id: str, slot: str, data: bytes, headers: dict | None = None):
    return client.put(
        f"/admin/tenants/{tenant_id}/branding/{slot}",
        headers=ADMIN if headers is None else headers,
        files={"file": ("upload", data, "image/png")},
    )


def test_only_sysadmins_can_read_or_change_branding(client, tenants):
    route = f"/admin/tenants/{tenants.active}/branding"
    for role, status in ((None, 401), ("admin", 403), ("user", 403)):
        headers = {"x-test-role": role} if role else {}
        assert client.get(route, headers=headers).status_code == status
        assert client.patch(route, headers=headers, json={"app_title": "Nope"}).status_code == status
        assert _upload(client, tenants.active, "logo", PNG, headers).status_code == status
        assert client.delete(f"{route}/logo", headers=headers).status_code == status
    assert TenantBrandingEntity.get_by_tenant_id(tenants.active) is None


def test_unbranded_tenant_reads_as_all_defaults(client, tenants):
    response = client.get(f"/admin/tenants/{tenants.active}/branding", headers=ADMIN)
    assert response.status_code == 200
    assert set(response.json().values()) == {None}


def test_patch_keeps_omitted_fields_and_resets_null_ones(client, tenants):
    route = f"/admin/tenants/{tenants.active}/branding"
    client.patch(route, headers=ADMIN, json={"app_title": "Acme Hub", "primary_color": "#AA0011"})

    response = client.patch(route, headers=ADMIN, json={"app_title": None, "font_family": "Acme Sans"})

    assert response.status_code == 200
    assert response.json()["app_title"] is None
    assert response.json()["primary_color"] == "#aa0011"
    assert response.json()["font_family"] == "Acme Sans"
    assert client.get(route, headers=ADMIN).json() == response.json()


@pytest.mark.parametrize(
    "body",
    [
        {"primary_color": "blue"},
        {"accent_color": "#abc"},
        {"font_family": "Arial; } * { display: none"},
        {"app_title": "x" * 61},
    ],
)
def test_invalid_values_change_nothing(client, tenants, body):
    route = f"/admin/tenants/{tenants.active}/branding"
    response = client.patch(route, headers=ADMIN, json={"app_title": "Must not persist", **body})
    assert response.status_code == 422
    assert TenantBrandingEntity.get_by_tenant_id(tenants.active) is None


def test_uploaded_logo_replaces_the_previous_one(client, tenants):
    first = _upload(client, tenants.active, "logo", PNG).json()["logo_image_id"]

    response = _upload(client, tenants.active, "logo", PNG)

    assert response.status_code == 200
    second = response.json()["logo_image_id"]
    assert second != first
    assert BrandingImageEntity.get_by_id(first) is None
    assert BrandingImageEntity.get_by_id(second).content_type == "image/png"


def test_favicon_accepts_ico_and_can_be_removed(client, tenants):
    uploaded = _upload(client, tenants.active, "favicon", ICO)
    assert uploaded.status_code == 200
    image_id = uploaded.json()["favicon_image_id"]
    assert BrandingImageEntity.get_by_id(image_id).content_type == "image/x-icon"

    removed = client.delete(f"/admin/tenants/{tenants.active}/branding/favicon", headers=ADMIN)

    assert removed.status_code == 200
    assert removed.json()["favicon_image_id"] is None
    assert BrandingImageEntity.get_by_id(image_id) is None


@pytest.mark.parametrize(
    ("slot", "data", "status"),
    [
        ("logo", SVG, 415),
        ("logo", ICO, 415),
        ("favicon", b"\xff\xd8\xff\xe0" + b"\x00" * 16, 415),
        ("logo", b"", 415),
        ("logo", PNG + b"\x00" * (512 * 1024), 413),
        ("favicon", PNG + b"\x00" * (128 * 1024), 413),
    ],
)
def test_refused_uploads_store_nothing(client, tenants, slot, data, status):
    assert _upload(client, tenants.active, slot, data).status_code == status
    assert TenantBrandingEntity.get_by_tenant_id(tenants.active) is None
    assert BrandingImageEntity.objects(tenant_id=tenants.active).count() == 0


def test_unknown_slot_is_rejected(client, tenants):
    assert _upload(client, tenants.active, "banner", PNG).status_code == 422


def test_unknown_and_orphaned_tenants_cannot_be_branded(client, tenants):
    missing = f"branding-missing-{uuid4().hex}"
    assert client.get(f"/admin/tenants/{missing}/branding", headers=ADMIN).status_code == 404
    assert client.patch(f"/admin/tenants/{missing}/branding", headers=ADMIN, json={}).status_code == 404
    assert _upload(client, missing, "logo", PNG).status_code == 404

    orphaned = f"/admin/tenants/{tenants.orphaned}/branding"
    assert client.get(orphaned, headers=ADMIN).status_code == 200
    assert client.patch(orphaned, headers=ADMIN, json={"app_title": "Nope"}).status_code == 409
    assert _upload(client, tenants.orphaned, "logo", PNG).status_code == 409
    assert TenantBrandingEntity.get_by_tenant_id(missing) is None
    assert TenantBrandingEntity.get_by_tenant_id(tenants.orphaned) is None
