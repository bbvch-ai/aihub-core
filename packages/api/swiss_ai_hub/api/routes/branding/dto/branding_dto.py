from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.persistence import TenantBrandingEntity


class BrandingDTO(BaseModel):
    """A tenant's branding. A null field means the platform default, which the UI supplies itself."""

    app_title: Annotated[str | None, Field(description="Browser tab title and the logo's alternative text")] = None
    primary_color: Annotated[str | None, Field(description="Hex colour (#rrggbb) of buttons and links")] = None
    accent_color: Annotated[str | None, Field(description="Hex colour (#rrggbb) of selected list and menu items")] = (
        None
    )
    font_family: Annotated[str | None, Field(description="Font tried before the platform fonts")] = None
    logo_image_id: Annotated[str | None, Field(description="Logo, served at /branding/images/{image_id}")] = None
    favicon_image_id: Annotated[str | None, Field(description="Favicon, served at /branding/images/{image_id}")] = None

    @classmethod
    def from_entity(cls, entity: TenantBrandingEntity | None) -> Self:
        if entity is None:
            return cls()
        return cls(
            app_title=entity.app_title,
            primary_color=entity.primary_color,
            accent_color=entity.accent_color,
            font_family=entity.font_family,
            logo_image_id=entity.logo_image_id,
            favicon_image_id=entity.favicon_image_id,
        )
