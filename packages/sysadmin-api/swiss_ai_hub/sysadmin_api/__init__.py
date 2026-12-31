from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.sysadmin_api.routes.access.sysadmin_access_controller import SysadminAccessController
    from swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_controller import TenantAdminController
    from swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.tenant_branding_admin_controller import (
        TenantBrandingAdminController,
    )
    from swiss_ai_hub.sysadmin_api.sysadmin_runner import SysadminApiRunner

__all__ = [
    "SysadminAccessController",
    "SysadminApiRunner",
    "TenantAdminController",
    "TenantBrandingAdminController",
]

_LAZY_IMPORTS: dict[str, str] = {
    "SysadminAccessController": "swiss_ai_hub.sysadmin_api.routes.access.sysadmin_access_controller",
    "SysadminApiRunner": "swiss_ai_hub.sysadmin_api.sysadmin_runner",
    "TenantAdminController": "swiss_ai_hub.sysadmin_api.routes.tenant_admin.tenant_admin_controller",
    "TenantBrandingAdminController": (
        "swiss_ai_hub.sysadmin_api.routes.tenant_branding_admin.tenant_branding_admin_controller"
    ),
}


def __getattr__(name: str) -> object:
    if name in _LAZY_IMPORTS:
        import importlib

        module = importlib.import_module(_LAZY_IMPORTS[name])
        value = getattr(module, name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
