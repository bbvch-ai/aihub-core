import math

from swiss_ai_hub.api.routes.branding.dto.branding_dto import BrandingDTO

_LIGHT_TEXT = "#ffffff"
_DARK_TEXT = "#0d0d0d"


class BrandingStylesheetService:
    """Turns the instance's branding into a stylesheet for Keycloak's sign-in page.

    Keycloak cannot read the branding, so the hub's Keycloak theme links this stylesheet from the hub. The
    selectors are those the theme's ``login.css`` styles; an unbranded instance gets an empty stylesheet and keeps
    the theme's own look. Colours were checked to be ``#rrggbb`` when saved and image ids are URL-safe tokens.
    """

    @staticmethod
    def keycloak_stylesheet(branding: BrandingDTO) -> str:
        rules: list[str] = []
        if branding.logo_image_id:
            # Relative to this stylesheet's own URL, so the browser fetches the logo from the hub, not Keycloak.
            logo_url = f"../images/{branding.logo_image_id}"
            rules.append(f'.pf-v5-c-login__main-header::before {{ background-image: url("{logo_url}"); }}')
        if branding.primary_color:
            rules.extend(BrandingStylesheetService._primary_button_rules(branding.primary_color))
        if branding.accent_color:
            rules.append(f".pf-v5-c-login__main {{ border-top: 4px solid {branding.accent_color}; }}")
        return "\n".join(rules)

    @staticmethod
    def _primary_button_rules(primary_color: str) -> list[str]:
        """The shades the UI's dark mode uses (400, and 300 on hover), because the sign-in page is always dark and a
        dark brand colour would vanish on its card."""
        base_color = BrandingStylesheetService._tint(primary_color, 19)
        hover_color = BrandingStylesheetService._tint(primary_color, 38)
        base_text = BrandingStylesheetService._readable_text_color(base_color)
        hover_text = BrandingStylesheetService._readable_text_color(hover_color)
        button = ".pf-v5-c-button.pf-m-primary"
        return [
            f"{button} {{ background-color: {base_color} !important; color: {base_text} !important; }}",
            f"{button}:hover {{ background-color: {hover_color} !important; color: {hover_text} !important; }}",
        ]

    @staticmethod
    def _tint(hex_color: str, white_percent: int) -> str:
        """PrimeUIX's ``tint``, which its ``palette()`` uses for the shades below 500, rounded the same way."""
        weight = white_percent / 100
        channels = (int(hex_color[start : start + 2], 16) for start in (1, 3, 5))
        return "#" + "".join(f"{math.floor(255 * weight + channel * (1 - weight) + 0.5):02x}" for channel in channels)

    @staticmethod
    def _readable_text_color(hex_color: str) -> str:
        """White or near-black, whichever contrasts more (WCAG), the same choice the UI makes for its buttons."""
        luminance = BrandingStylesheetService._relative_luminance(hex_color)
        return _LIGHT_TEXT if 1.05 / (luminance + 0.05) >= (luminance + 0.05) / 0.05 else _DARK_TEXT

    @staticmethod
    def _relative_luminance(hex_color: str) -> float:
        red, green, blue = (
            BrandingStylesheetService._channel_luminance(int(hex_color[start : start + 2], 16)) for start in (1, 3, 5)
        )
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    @staticmethod
    def _channel_luminance(channel: int) -> float:
        value = channel / 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
