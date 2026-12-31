class FakeRedis:
    """The Redis commands `InProgressRunRegistry` and `StepStore` use, with Redis' semantics, held in memory."""

    def __init__(self) -> None:
        self.sorted_sets: dict[str, dict[str, float]] = {}
        self.values: dict[str, bytes] = {}

    async def get(self, name: str) -> bytes | None:
        return self.values.get(name)

    async def set(self, name: str, value: bytes, ex: int | None = None) -> bool:
        self.values[name] = value
        return True

    async def exists(self, *names: str) -> int:
        return sum(name in self.values or name in self.sorted_sets for name in names)

    async def zadd(self, name: str, mapping: dict[str, float], lt: bool = False) -> int:
        members = self.sorted_sets.setdefault(name, {})
        added = 0
        for member, score in mapping.items():
            if member not in members:
                added += 1
                members[member] = score
            elif not lt or score < members[member]:
                members[member] = score
        return added

    async def zrem(self, name: str, *members: str) -> int:
        stored = self.sorted_sets.get(name, {})
        return sum(stored.pop(member, None) is not None for member in members)

    async def zrange(self, name: str, start: int, end: int, withscores: bool = False) -> list:
        entries = sorted(self.sorted_sets.get(name, {}).items(), key=lambda entry: (entry[1], entry[0]))
        selected = entries[start : None if end == -1 else end + 1]
        if withscores:
            return [(member.encode(), score) for member, score in selected]
        return [member.encode() for member, _ in selected]
