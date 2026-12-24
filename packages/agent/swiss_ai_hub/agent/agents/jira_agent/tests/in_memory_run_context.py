"""A run context without Valkey."""

import json
from collections.abc import Callable
from typing import Any


class InMemoryRunContext:
    """Keeps values as JSON text, so what a store cannot keep fails here too."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str, default: Any = None) -> Any:
        return json.loads(self.values[key]) if key in self.values else default

    async def set(self, key: str, value: Any) -> None:
        self.values[key] = json.dumps(value)

    async def set_if_absent(self, key: str, value: Any) -> bool:
        if key in self.values:
            return False
        await self.set(key, value)
        return True

    async def update(self, key: str, change: Callable[[Any], Any], default: Any = None) -> Any:
        await self.set(key, change(await self.get(key, default)))
        return await self.get(key)

    async def pop(self, key: str, default: Any = None) -> Any:
        value = await self.get(key, default)
        self.values.pop(key, None)
        return value

    async def get_all(self) -> dict[str, Any]:
        return {key: json.loads(value) for key, value in self.values.items()}
