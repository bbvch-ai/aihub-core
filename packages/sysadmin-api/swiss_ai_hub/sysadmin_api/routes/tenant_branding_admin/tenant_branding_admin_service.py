from fastapi import HTTPException, UploadFile
from keycloak import KeycloakGetError
from swiss_ai_hub.api import BrandingDTO
from swiss_ai_hub.core.auth import KeycloakAdminService
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import (
    BrandingImageEntity,
    BrandingImageSlot,
    TenantBrandingEntity,
    TenantMetadataEntity,
)

from swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.dto.update_tenant_branding_request import (
    UpdateTenantBrandingRequest,
)

_TENANT_NOT_FOUND = "Tenant not found."


class TenantBrandingAdminService:
    """Sets tenant branding for system administrators.

    Follows the metadata's rule: an orphaned tenant (metadata without a Keycloak group) can be read but not
    changed, and a tenant without metadata does not exist here at all.
    """

    @staticmethod
    @trace_fn
    async def get_branding(tenant_id: str) -> BrandingDTO:
        if not TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id):
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        return BrandingDTO.from_entity(TenantBrandingEntity.get_by_tenant_id(tenant_id))

    @staticmethod
    @trace_fn
    async def update_branding(tenant_id: str, data: UpdateTenantBrandingRequest) -> BrandingDTO:
        await TenantBrandingAdminService._ensure_editable(tenant_id)
        return BrandingDTO.from_entity(TenantBrandingEntity.update_values(tenant_id, data))

    @staticmethod
    @trace_fn
    async def replace_image(tenant_id: str, slot: BrandingImageSlot, file: UploadFile) -> BrandingDTO:
        """Reads one byte past the limit, so an oversized upload is refused without reading all of it."""
        await TenantBrandingAdminService._ensure_editable(tenant_id)
        data = await file.read(slot.max_bytes + 1)
        if len(data) > slot.max_bytes:
            raise HTTPException(status_code=413, detail=f"The {slot} may be at most {slot.max_bytes // 1024} KB.")
        content_type = BrandingImageEntity.detect_content_type(data)
        if content_type not in slot.content_types:
            allowed = ", ".join(sorted(slot.content_types))
            raise HTTPException(status_code=415, detail=f"The {slot} must be one of: {allowed}.")
        return BrandingDTO.from_entity(TenantBrandingEntity.replace_image(tenant_id, slot, data, content_type))

    @staticmethod
    @trace_fn
    async def remove_image(tenant_id: str, slot: BrandingImageSlot) -> BrandingDTO:
        await TenantBrandingAdminService._ensure_editable(tenant_id)
        return BrandingDTO.from_entity(TenantBrandingEntity.remove_image(tenant_id, slot))

    @staticmethod
    async def _ensure_editable(tenant_id: str) -> None:
        if not TenantMetadataEntity.get_metadata_by_tenant_id(tenant_id):
            raise HTTPException(status_code=404, detail=_TENANT_NOT_FOUND)
        try:
            await KeycloakAdminService.get_tenant_group(tenant_id)
        except KeycloakGetError:
            raise HTTPException(
                status_code=409,
                detail=f"Tenant '{tenant_id}' is orphaned (Keycloak group missing) and cannot be edited.",
            )
