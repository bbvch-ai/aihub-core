from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

HEX_COLOR_PATTERN = r"^#[0-9a-fA-F]{6}$"


class TenantBrandingValues(BaseModel):
    """The text-valued branding of a tenant.

    A field left out keeps its value and a field sent as null returns to the platform default, so callers
    must read ``model_fields_set`` rather than test for None. The font name is written into CSS, hence the
    narrow character set.
    """

    app_title: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=60),
            Field(description="Shown in the browser tab and as the logo's alternative text."),
        ]
        | None
    ) = None
    primary_color: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, to_lower=True, pattern=HEX_COLOR_PATTERN),
            Field(description="Hex colour (#rrggbb) of buttons, links and the active navigation item."),
        ]
        | None
    ) = None
    accent_color: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, to_lower=True, pattern=HEX_COLOR_PATTERN),
            Field(description="Hex colour (#rrggbb) of selected items in lists and menus and of the login page panel."),
        ]
        | None
    ) = None
    font_family: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 \-]{0,63}$"),
            Field(
                description="Name of a font installed on the users' devices, tried before the platform fonts. "
                "Letters, digits, spaces and hyphens only."
            ),
        ]
        | None
    ) = None
