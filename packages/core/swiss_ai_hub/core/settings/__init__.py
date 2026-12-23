from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.settings.deployment_settings import DeploymentSettings
    from swiss_ai_hub.core.settings.environment_settings import EnvironmentSettings

__all__ = [
    "DeploymentSettings",
    "EnvironmentSettings",
]

_LAZY_IMPORTS: dict[str, str] = {
    "DeploymentSettings": "swiss_ai_hub.core.settings.deployment_settings",
    "EnvironmentSettings": "swiss_ai_hub.core.settings.environment_settings",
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
