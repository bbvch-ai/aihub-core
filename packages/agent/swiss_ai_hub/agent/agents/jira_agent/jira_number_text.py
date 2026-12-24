from decimal import Decimal
from typing import Annotated


class JiraNumberText:
    """Numbers as every result of the tools writes them."""

    @staticmethod
    def rate(rate: Annotated[float | Decimal, "A part of 1"]) -> str:
        return f"{100 * rate:.1f} %"

    @classmethod
    def percent(
        cls,
        part: Annotated[int | Decimal, "The tickets or points meant"],
        whole: Annotated[int | Decimal, "All of them, more than zero"],
    ) -> str:
        return cls.rate(part / whole)

    @classmethod
    def share(
        cls,
        part: Annotated[int | Decimal, "The tickets or points meant"],
        whole: Annotated[int | Decimal, "All of them, more than zero"],
    ) -> str:
        """`23 of 78 (29.5 %)`."""
        return f"{cls.plain(part)} of {cls.plain(whole)} ({cls.percent(part, whole)})"

    @staticmethod
    def plain(number: Annotated[int | Decimal, "A number of tickets, or a sum"]) -> str:
        """`0.5`, `100`: no exponent and no zeros at the end."""
        return f"{number.normalize():f}" if isinstance(number, Decimal) else str(number)

    @staticmethod
    def tickets(number: Annotated[int, "How many"]) -> str:
        return f"{number} {'ticket' if number == 1 else 'tickets'}"
