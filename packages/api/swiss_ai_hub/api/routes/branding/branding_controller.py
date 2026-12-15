from typing import Annotated, Self

from fastapi import Path, Response, Security
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.routes import Controller

from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.routes.branding.branding_service import BrandingService
from swiss_ai_hub.api.routes.branding.branding_stylesheet_service import BrandingStylesheetService
from swiss_ai_hub.api.routes.branding.dto.branding_dto import BrandingDTO

# A new upload gets a new id, so the bytes behind an id never change. The policy keeps an image opened
# directly from running anything, should a stored file ever be more than it claims.
_IMAGE_HEADERS = {
    "Cache-Control": "public, max-age=31536000, immutable",
    "Content-Security-Policy": "default-src 'none'",
    "X-Content-Type-Options": "nosniff",
}
# Short, so a sysadmin's change reaches Keycloak's sign-in page within a minute.
_STYLESHEET_HEADERS = {"Cache-Control": "public, max-age=60", "X-Content-Type-Options": "nosniff"}


class BrandingController(Controller):
    """Serves tenant branding to the UI.

    Not a ``TenantScopedController``: every one of those becomes an app in the navigation. The tenant route
    still carries ``{tenant_id}``, so the auth handler checks membership as on any tenant route. The
    anonymous routes reveal nothing about which tenants exist: two return only the instance's own
    branding, the third needs an image id that only a member could have read.
    """

    name = ApiLocaleString.from_i18n_path("api.controllers.branding.name")
    description = ApiLocaleString.from_i18n_path("api.controllers.branding.description")
    icon = "mage:image"

    def __init__(
        self, *, auth: AuthHandler, route: str = "/branding", additionally_required_permission: str | None = None
    ):
        super().__init__(auth=auth, route=route, additionally_required_permission=additionally_required_permission)

    def get_default_branding(self, route: str = "/default") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_default_branding() -> BrandingDTO:
            """The instance's own branding, shown on the login page."""
            return BrandingService.get_default_branding()

        return self

    def get_keycloak_stylesheet(self, route: str = "/default/keycloak.css") -> Self:
        @self.router.get(route, tags=self.tags, response_class=Response, responses={200: {"content": {"text/css": {}}}})
        async def get_keycloak_stylesheet() -> Response:
            """The instance's branding as a stylesheet, linked by the hub's theme for Keycloak's sign-in page."""
            stylesheet = BrandingStylesheetService.keycloak_stylesheet(BrandingService.get_default_branding())
            return Response(content=stylesheet, media_type="text/css", headers=_STYLESHEET_HEADERS)

        return self

    def get_tenant_branding(self, route: str = "/tenants/{tenant_id}") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_tenant_branding(
            tenant_id: Annotated[str, Path(description="Tenant to read, or `active` for the caller's active tenant")],
            user: Annotated[UserIdentity, Security(self.authenticated_user())],
        ) -> BrandingDTO:
            """The branding of a tenant the caller belongs to."""
            return BrandingService.get_tenant_branding(user.acting_within_tenant.id)

        return self

    def get_branding_image(self, route: str = "/images/{image_id}") -> Self:
        @self.router.get(
            route,
            tags=self.tags,
            response_class=Response,
            responses={200: {"content": {"image/png": {}, "image/jpeg": {}, "image/webp": {}, "image/x-icon": {}}}},
        )
        async def get_branding_image(
            image_id: Annotated[str, Path(description="Id from a branding's logo_image_id or favicon_image_id")],
        ) -> Response:
            """A logo or favicon, cacheable for good because a new upload gets a new id."""
            image = BrandingService.get_image(image_id)
            return Response(content=bytes(image.data), media_type=image.content_type, headers=_IMAGE_HEADERS)

        return self
