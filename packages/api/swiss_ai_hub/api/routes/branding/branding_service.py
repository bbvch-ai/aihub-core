from fastapi import HTTPException
from swiss_ai_hub.core.infrastructure import StartupTenantSettings, trace_fn
from swiss_ai_hub.core.persistence import BrandingImageEntity, TenantBrandingEntity

from swiss_ai_hub.api.routes.branding.dto.branding_dto import BrandingDTO


class BrandingService:
    @staticmethod
    @trace_fn
    def get_tenant_branding(tenant_id: str) -> BrandingDTO:
        return BrandingDTO.from_entity(TenantBrandingEntity.get_by_tenant_id(tenant_id))

    @staticmethod
    @trace_fn
    def get_default_branding() -> BrandingDTO:
        """The startup tenant's branding is the instance's own: the only one shown before anyone signs in."""
        return BrandingService.get_tenant_branding(StartupTenantSettings().ID)

    @staticmethod
    @trace_fn
    def get_image(image_id: str) -> BrandingImageEntity:
        image = BrandingImageEntity.get_by_id(image_id)
        if image is None:
            raise HTTPException(status_code=404, detail="Image not found.")
        return image
