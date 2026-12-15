from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.persistence.openwebui.openwebui_mod_entity import OpenWebuiModEntity
    from swiss_ai_hub.core.persistence.openwebui.openwebui_mod_global_entity import OpenWebuiModGlobalEntity

__all__ = ["OpenWebuiModEntity", "OpenWebuiModGlobalEntity"]


def __getattr__(name: str) -> object:
    if name == "OpenWebuiModEntity":
        from swiss_ai_hub.core.persistence.openwebui.openwebui_mod_entity import OpenWebuiModEntity

        globals()[name] = OpenWebuiModEntity
        return OpenWebuiModEntity
    if name == "OpenWebuiModGlobalEntity":
        from swiss_ai_hub.core.persistence.openwebui.openwebui_mod_global_entity import OpenWebuiModGlobalEntity

        globals()[name] = OpenWebuiModGlobalEntity
        return OpenWebuiModGlobalEntity
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
