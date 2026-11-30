from datetime import UTC, datetime
from typing import Self

from mongoengine import DateTimeField, Document, StringField

from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.branding.branding_image_entity import BrandingImageEntity
from swiss_ai_hub.core.persistence.branding.branding_image_slot import BrandingImageSlot
from swiss_ai_hub.core.persistence.branding.tenant_branding_values import TenantBrandingValues


class TenantBrandingEntity(Document):
    """How a tenant presents the hub: title, colours, font, logo and favicon.

    Kept apart from ``TenantMetadataEntity``, because every save of that entity re-syncs OpenWebUI access
    (``AccessChangeHook``) and the tenant list would load every tenant's images. An empty field means the
    platform default, so an unbranded tenant needs no row at all. Like the metadata, a row says nothing
    about whether the tenant exists; Keycloak does.
    """

    meta = {"collection": "tenant_branding", "strict": False}

    id = StringField(primary_key=True)
    app_title = StringField(null=True)
    primary_color = StringField(null=True)
    accent_color = StringField(null=True)
    font_family = StringField(null=True)
    logo_image_id = StringField(null=True)
    favicon_image_id = StringField(null=True)
    updated_at = DateTimeField(default=lambda: datetime.now(UTC))

    @classmethod
    @trace_fn
    def get_by_tenant_id(cls, tenant_id: str) -> Self | None:
        return cls.objects(id=tenant_id).first()

    @classmethod
    @trace_fn
    def update_values(cls, tenant_id: str, values: TenantBrandingValues) -> Self:
        branding = cls._get_or_new(tenant_id)
        for field, value in values.model_dump(exclude_unset=True).items():
            setattr(branding, field, value)
        return branding._save_now()

    @classmethod
    @trace_fn
    def replace_image(cls, tenant_id: str, slot: BrandingImageSlot, data: bytes, content_type: str) -> Self:
        """Stores the new image before pointing at it, so the branding never names an image that is not there."""
        branding = cls._get_or_new(tenant_id)
        previous_image_id = getattr(branding, slot.image_id_field)
        image = BrandingImageEntity.store(tenant_id, data, content_type)
        setattr(branding, slot.image_id_field, image.id)
        branding._save_now()
        if previous_image_id:
            BrandingImageEntity.delete_by_id(previous_image_id)
        return branding

    @classmethod
    @trace_fn
    def remove_image(cls, tenant_id: str, slot: BrandingImageSlot) -> Self:
        branding = cls._get_or_new(tenant_id)
        previous_image_id = getattr(branding, slot.image_id_field)
        setattr(branding, slot.image_id_field, None)
        branding._save_now()
        if previous_image_id:
            BrandingImageEntity.delete_by_id(previous_image_id)
        return branding

    @classmethod
    @trace_fn
    def delete_for_tenant(cls, tenant_id: str) -> None:
        cls.objects(id=tenant_id).delete()
        BrandingImageEntity.delete_for_tenant(tenant_id)

    @classmethod
    def _get_or_new(cls, tenant_id: str) -> Self:
        return cls.get_by_tenant_id(tenant_id) or cls(id=tenant_id)

    def _save_now(self) -> Self:
        self.updated_at = datetime.now(UTC)
        self.save()
        return self
