from collections.abc import AsyncIterator
from fnmatch import fnmatch


class ModTestRedis:
    def __init__(self) -> None:
        self.now = 0.0
        self.records: dict[str, tuple[str, float]] = {}
        self.messages: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> int:
        self.messages.append((channel, message))
        return 0

    async def set(self, key: str, value: str, *, ex: int) -> bool:
        self.records[key] = (value, self.now + ex)
        return True

    async def scan_iter(self, *, match: str) -> AsyncIterator[str]:
        for key, (_, expiry) in list(self.records.items()):
            if expiry > self.now and fnmatch(key, match):
                yield key

    async def mget(self, keys: list[str]) -> list[str | None]:
        return [
            self.records[key][0] if key in self.records and self.records[key][1] > self.now else None for key in keys
        ]
