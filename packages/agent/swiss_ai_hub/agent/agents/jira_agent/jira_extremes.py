from collections.abc import Mapping
from decimal import Decimal
from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_number_text import JiraNumberText


class JiraExtremes:
    """The highest and the lowest of several numbers, named by code because a model reading a long list picks wrong.
    Every one of a tie is named."""

    @classmethod
    def lines(
        cls,
        counts: Annotated[
            Mapping[str, int | Decimal], "How many tickets or points by value, only values that have some"
        ],
        most: Annotated[str, "The word for the highest"] = "Most",
        fewest: Annotated[str, "The word for the lowest"] = "Fewest",
    ) -> list[str]:
        """Nothing to compare below two values."""
        if len(counts) < 2:
            return []
        return [
            f"{most}: {cls._named(counts, max(counts.values()))}. {fewest}: {cls._named(counts, min(counts.values()))}."
        ]

    @staticmethod
    def _named(counts: Mapping[str, int | Decimal], number: int | Decimal) -> str:
        names = [name for name, count in counts.items() if count == number]
        return f"{', '.join(names)} ({JiraNumberText.plain(number)}{' each, a tie' if len(names) > 1 else ''})"
