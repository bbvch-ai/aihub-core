from collections.abc import Generator
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from mongoengine import connect, disconnect
from swiss_ai_hub.core.auth import AuthHandler, UserIdentity
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings
from swiss_ai_hub.core.persistence import BrandingImageSlot, TenantBrandingEntity, TenantBrandingValues

from swiss_ai_hub.api.routes.branding import branding_service
from swiss_ai_hub.api.routes.branding.branding_controller import BrandingController

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


@pytest.fixture
def tenants(monkeypatch) -> Generator[SimpleNamespace]:
    """Throwaway tenant ids, so the dev database's own branding rows are never touched."""
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    ids = SimpleNamespace(startup=f"branding-startup-{uuid4().hex}", member=f"branding-member-{uuid4().hex}")
    monkeypatch.setattr(branding_service, "StartupTenantSettings", lambda: SimpleNamespace(ID=ids.startup))
    yield ids
    for tenant_id in vars(ids).values():
        TenantBrandingEntity.delete_for_tenant(tenant_id)
    disconnect()


@pytest.fixture
def client(tenants) -> TestClient:
    """The fake handler records whether a request carried a tenant, which is what makes the real
    handlers check membership; it then acts within the member tenant whatever the path names."""

    async def authenticate(request: Request) -> UserIdentity:
        if not request.headers.get("x-test-user"):
            raise HTTPException(status_code=401)
        request.app.state.tenant_in_request = AuthHandler.has_tenant_in_request(request)
        return UserIdentity(
            id="test-user",
            name="Test",
            email="test@example.com",
            roles=["user"],
            acting_within_tenant={"id": tenants.member, "name": "Member", "access_rules": []},
        )

    app = FastAPI()
    (
        BrandingController(auth=authenticate)
        .get_default_branding()
        .get_keycloak_stylesheet()
        .get_tenant_branding()
        .get_branding_image()
        .mount(app, SimpleNamespace())
    )
    return TestClient(app)


def test_unbranded_tenant_gets_only_nulls(client, tenants):
    response = client.get("/branding/default")
    assert response.status_code == 200
    assert response.json() == {
        "app_title": None,
        "primary_color": None,
        "accent_color": None,
        "font_family": None,
        "logo_image_id": None,
        "favicon_image_id": None,
    }


def test_anonymous_default_shows_the_startup_tenant_and_no_other(client, tenants):
    TenantBrandingEntity.update_values(tenants.startup, TenantBrandingValues(app_title="Instance Hub"))
    TenantBrandingEntity.update_values(tenants.member, TenantBrandingValues(app_title="Customer Hub"))

    assert client.get("/branding/default").json()["app_title"] == "Instance Hub"


def test_tenant_branding_needs_a_login_and_goes_through_tenant_resolution(client, tenants):
    TenantBrandingEntity.update_values(tenants.member, TenantBrandingValues(primary_color="#123abc"))

    assert client.get(f"/branding/tenants/{tenants.member}").status_code == 401
    response = client.get("/branding/tenants/active", headers={"x-test-user": "1"})

    assert response.status_code == 200
    assert response.json()["primary_color"] == "#123abc"
    assert client.app.state.tenant_in_request is True


def test_image_is_served_with_its_type_and_immutable_caching(client, tenants):
    branding = TenantBrandingEntity.replace_image(tenants.member, BrandingImageSlot.LOGO, PNG, "image/png")

    response = client.get(f"/branding/images/{branding.logo_image_id}")

    assert response.status_code == 200
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert "immutable" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "default-src 'none'"


def test_unknown_image_is_not_found(client):
    assert client.get("/branding/images/does-not-exist").status_code == 404


def test_keycloak_stylesheet_of_an_unbranded_instance_is_empty(client):
    response = client.get("/branding/default/keycloak.css")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.text == ""


def test_keycloak_stylesheet_carries_the_instance_logo_and_colours(client, tenants):
    TenantBrandingEntity.update_values(
        tenants.startup, TenantBrandingValues(primary_color="#0055aa", accent_color="#f59e0b")
    )
    branding = TenantBrandingEntity.replace_image(tenants.startup, BrandingImageSlot.LOGO, PNG, "image/png")

    stylesheet = client.get("/branding/default/keycloak.css").text

    assert f'url("../images/{branding.logo_image_id}")' in stylesheet
    assert "background-color: #3075ba !important; color: #ffffff !important;" in stylesheet
    assert "border-top: 4px solid #f59e0b;" in stylesheet


def test_keycloak_stylesheet_keeps_labels_readable_on_a_light_primary(client, tenants):
    TenantBrandingEntity.update_values(tenants.startup, TenantBrandingValues(primary_color="#ffd54f"))

    assert "color: #0d0d0d !important;" in client.get("/branding/default/keycloak.css").text


def test_keycloak_stylesheet_ignores_other_tenants(client, tenants):
    TenantBrandingEntity.update_values(tenants.member, TenantBrandingValues(primary_color="#123abc"))

    assert client.get("/branding/default/keycloak.css").text == ""


def test_keycloak_stylesheet_lightens_the_primary_as_the_ui_does_in_dark_mode(client, tenants):
    """Keycloak's sign-in page is always dark, so a near-black brand colour must not vanish on its card."""
    TenantBrandingEntity.update_values(tenants.startup, TenantBrandingValues(primary_color="#111827"))

    stylesheet = client.get("/branding/default/keycloak.css").text

    assert "background-color: #3e4450 !important;" in stylesheet
    assert "background-color: #6b7079 !important;" in stylesheet
