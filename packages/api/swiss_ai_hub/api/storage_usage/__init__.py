from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from swiss_ai_hub.api.storage_usage.knowledge_database_share import KnowledgeDatabaseShare
    from swiss_ai_hub.api.storage_usage.knowledge_database_shares import KnowledgeDatabaseShares
    from swiss_ai_hub.api.storage_usage.memory_shares import MemoryShares
    from swiss_ai_hub.api.storage_usage.storage_ownership_runner import StorageOwnershipRunner

__all__ = [
    "KnowledgeDatabaseShare",
    "KnowledgeDatabaseShares",
    "MemoryShares",
    "StorageOwnershipRunner",
]

_LAZY_IMPORTS: dict[str, str] = {
    "KnowledgeDatabaseShare": "swiss_ai_hub.api.storage_usage.knowledge_database_share",
    "KnowledgeDatabaseShares": "swiss_ai_hub.api.storage_usage.knowledge_database_shares",
    "MemoryShares": "swiss_ai_hub.api.storage_usage.memory_shares",
    "StorageOwnershipRunner": "swiss_ai_hub.api.storage_usage.storage_ownership_runner",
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
