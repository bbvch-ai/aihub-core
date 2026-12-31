from collections.abc import Generator
from uuid import uuid4

import pytest
from mongoengine import connect, disconnect
from pydantic import ValidationError

from swiss_ai_hub.core.infrastructure.api.ai_hub_settings import AIHubSettings
from swiss_ai_hub.core.infrastructure.mongo.mongo_settings import MongoSettings
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.branding.branding_image_entity import BrandingImageEntity
from swiss_ai_hub.core.persistence.branding.branding_image_slot import BrandingImageSlot
from swiss_ai_hub.core.persistence.branding.tenant_branding_entity import TenantBrandingEntity
from swiss_ai_hub.core.persistence.branding.tenant_branding_values import TenantBrandingValues

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
ICO = b"\x00\x00\x01\x00" + b"\x00" * 16


@pytest.fixture
def tenant_ids() -> Generator[tuple[str, str]]:
    """Rows of the dev database are left alone: only the two throwaway tenants are cleaned up."""
    connect(db=AIHubSettings().MONGO_MAIN_DB_NAME, host=MongoSettings().CONNECTION_STRING.get_secret_value())
    ids = (f"branding-test-{uuid4().hex}", f"branding-test-{uuid4().hex}")
    yield ids
    for tenant_id in ids:
        TenantBrandingEntity.delete_for_tenant(tenant_id)
    disconnect()


def test_update_changes_only_the_fields_sent_and_null_restores_the_default(tenant_ids):
    tenant_id = tenant_ids[0]
    TenantBrandingEntity.update_values(
        tenant_id, TenantBrandingValues(app_title="Acme Hub", primary_color="#AA0011", font_family="Acme Sans")
    )

    branding = TenantBrandingEntity.update_values(
        tenant_id, TenantBrandingValues(app_title=None, accent_color="#00ff00")
    )

    assert branding.app_title is None
    assert branding.primary_color == "#aa0011"
    assert branding.accent_color == "#00ff00"
    assert branding.font_family == "Acme Sans"
    assert TenantBrandingEntity.get_by_tenant_id(tenant_id).primary_color == "#aa0011"


def test_replacing_an_image_gives_it_a_new_id_and_removes_the_old_one(tenant_ids):
    tenant_id = tenant_ids[0]
    first = TenantBrandingEntity.replace_image(tenant_id, BrandingImageSlot.LOGO, PNG, "image/png").logo_image_id

    second = TenantBrandingEntity.replace_image(tenant_id, BrandingImageSlot.LOGO, PNG, "image/png").logo_image_id

    assert second != first
    assert BrandingImageEntity.get_by_id(first) is None
    assert bytes(BrandingImageEntity.get_by_id(second).data) == PNG


def test_removing_an_image_leaves_the_other_slot(tenant_ids):
    tenant_id = tenant_ids[0]
    logo_id = TenantBrandingEntity.replace_image(tenant_id, BrandingImageSlot.LOGO, PNG, "image/png").logo_image_id
    favicon_id = TenantBrandingEntity.replace_image(
        tenant_id, BrandingImageSlot.FAVICON, ICO, "image/x-icon"
    ).favicon_image_id

    branding = TenantBrandingEntity.remove_image(tenant_id, BrandingImageSlot.LOGO)

    assert branding.logo_image_id is None
    assert branding.favicon_image_id == favicon_id
    assert BrandingImageEntity.get_by_id(logo_id) is None
    assert BrandingImageEntity.get_by_id(favicon_id) is not None


def test_tenant_cascade_delete_removes_its_branding_and_images_only(tenant_ids):
    deleted, kept = tenant_ids
    deleted_logo = TenantBrandingEntity.replace_image(deleted, BrandingImageSlot.LOGO, PNG, "image/png").logo_image_id
    kept_logo = TenantBrandingEntity.replace_image(kept, BrandingImageSlot.LOGO, PNG, "image/png").logo_image_id

    TenantMetadataEntity.cascade_delete_tenant_data(deleted)

    assert TenantBrandingEntity.get_by_tenant_id(deleted) is None
    assert BrandingImageEntity.get_by_id(deleted_logo) is None
    assert TenantBrandingEntity.get_by_tenant_id(kept).logo_image_id == kept_logo
    assert BrandingImageEntity.get_by_id(kept_logo) is not None


@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        (PNG, "image/png"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 16, "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (ICO, "image/x-icon"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', None),
        (b"GIF89a", None),
    ],
)
def test_image_format_comes_from_the_bytes(data, content_type):
    assert BrandingImageEntity.detect_content_type(data) == content_type


@pytest.mark.parametrize(
    "values",
    [
        {"primary_color": "red"},
        {"primary_color": "#fff"},
        {"accent_color": "#12345g"},
        {"font_family": "Arial; } body { display: none"},
        {"font_family": "'Acme'"},
        {"font_family": " "},
        {"app_title": ""},
        {"app_title": "x" * 61},
    ],
)
def test_invalid_values_are_rejected(values):
    with pytest.raises(ValidationError):
        TenantBrandingValues.model_validate(values)
