from typing import Annotated


class JiraNumberText:
    """Numbers as every result of the tools writes them."""

    @staticmethod
    def rate(rate: Annotated[float, "A part of 1"]) -> str:
        return f"{100 * rate:.1f} %"

    @classmethod
    def percent(
        cls, part: Annotated[int, "The tickets meant"], whole: Annotated[int, "All of them, at least one"]
    ) -> str:
        return cls.rate(part / whole)

    @classmethod
    def share(cls, part: Annotated[int, "The tickets meant"], whole: Annotated[int, "All of them"]) -> str:
        """`23 of 78 (29.5 %)`."""
        return f"{part} of {whole} ({cls.percent(part, whole)})"

    @staticmethod
    def tickets(number: Annotated[int, "How many"]) -> str:
        return f"{number} {'ticket' if number == 1 else 'tickets'}"
