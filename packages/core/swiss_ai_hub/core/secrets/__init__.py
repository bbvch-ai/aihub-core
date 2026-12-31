from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.core.secrets.secret_encryption_service import SecretEncryptionService
    from swiss_ai_hub.core.secrets.secret_path_transformer import SecretPathTransformer
    from swiss_ai_hub.core.secrets.secret_redactor import SecretRedactor
    from swiss_ai_hub.core.secrets.telemetry_redactor import TelemetryRedactor

__all__ = ["SecretEncryptionService", "SecretPathTransformer", "SecretRedactor", "TelemetryRedactor"]

_LAZY_IMPORTS = {
    "SecretEncryptionService": "swiss_ai_hub.core.secrets.secret_encryption_service",
    "SecretPathTransformer": "swiss_ai_hub.core.secrets.secret_path_transformer",
    "SecretRedactor": "swiss_ai_hub.core.secrets.secret_redactor",
    "TelemetryRedactor": "swiss_ai_hub.core.secrets.telemetry_redactor",
}


def __getattr__(name: str):
    if name in _LAZY_IMPORTS:
        from importlib import import_module

        value = getattr(import_module(_LAZY_IMPORTS[name]), name)
        globals()[name] = value
        return value
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)
