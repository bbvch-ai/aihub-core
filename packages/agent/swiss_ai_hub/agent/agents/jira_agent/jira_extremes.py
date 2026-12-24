from collections.abc import Mapping
from typing import Annotated


class JiraExtremes:
    """The highest and the lowest of several numbers, named by code because a model reading a long list picks wrong.
    Every one of a tie is named."""

    @classmethod
    def lines(
        cls, counts: Annotated[Mapping[str, int], "How many tickets by value, only values that have some"]
    ) -> list[str]:
        """Nothing to compare below two values."""
        if len(counts) < 2:
            return []
        return [
            f"Most: {cls._named(counts, max(counts.values()))}. Fewest: {cls._named(counts, min(counts.values()))}."
        ]

    @staticmethod
    def _named(counts: Mapping[str, int], number: int) -> str:
        names = [name for name, count in counts.items() if count == number]
        return f"{', '.join(names)} ({number}{' each, a tie' if len(names) > 1 else ''})"
