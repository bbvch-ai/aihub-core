from enum import StrEnum


class BrandingImageSlot(StrEnum):
    """An image a tenant can brand.

    Only raster formats are accepted: the images are served from the app's own origin, where an SVG opened
    directly would run its scripts.
    """

    LOGO = "logo"
    FAVICON = "favicon"

    @property
    def image_id_field(self) -> str:
        return f"{self.value}_image_id"

    @property
    def max_bytes(self) -> int:
        match self:
            case BrandingImageSlot.LOGO:
                return 512 * 1024
            case BrandingImageSlot.FAVICON:
                return 128 * 1024

    @property
    def content_types(self) -> frozenset[str]:
        match self:
            case BrandingImageSlot.LOGO:
                return frozenset({"image/png", "image/jpeg", "image/webp"})
            case BrandingImageSlot.FAVICON:
                return frozenset({"image/png", "image/x-icon"})
