from typing import Annotated, Self

from fastapi import File, Path, Security, UploadFile
from swiss_ai_hub.api import BrandingDTO
from swiss_ai_hub.core.auth import AuthHandler, UserIdentity
from swiss_ai_hub.core.persistence import BrandingImageSlot
from swiss_ai_hub.core.routes import Controller

from swiss_ai_hub.sysadmin_api.i18n import SysadminApiLocaleString
from swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.dto.update_tenant_branding_request import (
    UpdateTenantBrandingRequest,
)
from swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.tenant_branding_admin_service import (
    TenantBrandingAdminService,
)


class TenantBrandingAdminController(Controller):
    """System administrator endpoints that set a tenant's branding.

    Shares the ``/admin/tenants`` base with ``TenantAdminController`` but stays separate: branding has its own
    row and its own image uploads, and none of it touches the tenant metadata. Every response is the whole
    branding, so a client can show the result of a change without reading it again.
    """

    name = SysadminApiLocaleString.from_i18n_path("sysadmin.controllers.tenant_branding_admin.name")
    description = SysadminApiLocaleString.from_i18n_path("sysadmin.controllers.tenant_branding_admin.description")
    icon = "mage:image"

    _BRANDING_ROUTE = "/{tenant_id}/branding"
    _IMAGE_ROUTE = "/{tenant_id}/branding/{slot}"

    def __init__(self, *, auth: AuthHandler, route: str = "/admin/tenants"):
        super().__init__(auth=auth, route=route)

    def get_tenant_branding(self, route: str = _BRANDING_ROUTE) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_tenant_branding(
            tenant_id: str,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> BrandingDTO:
            """A tenant's branding; null fields use the platform default."""
            return await TenantBrandingAdminService.get_branding(tenant_id)

        return self

    def update_tenant_branding(self, route: str = _BRANDING_ROUTE) -> Self:
        @self.router.patch(route, tags=self.tags)
        async def update_tenant_branding(
            tenant_id: str,
            data: UpdateTenantBrandingRequest,
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> BrandingDTO:
            """Changes the fields sent; a field sent as null returns to the platform default."""
            return await TenantBrandingAdminService.update_branding(tenant_id, data)

        return self

    def upload_tenant_branding_image(self, route: str = _IMAGE_ROUTE) -> Self:
        @self.router.put(route, tags=self.tags)
        async def upload_tenant_branding_image(
            tenant_id: str,
            slot: Annotated[BrandingImageSlot, Path(description="Which image to replace")],
            file: Annotated[
                UploadFile,
                File(description="Logo: PNG, JPEG or WebP up to 512 KB. Favicon: PNG or ICO up to 128 KB."),
            ],
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> BrandingDTO:
            """Replaces the tenant's logo or favicon. No SVG: served from the app's origin, it could run scripts."""
            return await TenantBrandingAdminService.replace_image(tenant_id, slot, file)

        return self

    def delete_tenant_branding_image(self, route: str = _IMAGE_ROUTE) -> Self:
        @self.router.delete(route, tags=self.tags)
        async def delete_tenant_branding_image(
            tenant_id: str,
            slot: Annotated[BrandingImageSlot, Path(description="Which image to remove")],
            _: Annotated[UserIdentity, Security(self.sys_admin_user())],
        ) -> BrandingDTO:
            """Removes the tenant's logo or favicon, so the platform default shows again."""
            return await TenantBrandingAdminService.remove_image(tenant_id, slot)

        return self
