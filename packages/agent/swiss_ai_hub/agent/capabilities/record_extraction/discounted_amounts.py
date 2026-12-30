import re
from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

_WORD = re.compile(r"[^\W_]+")
_RATE_WORDS = frozenset({"percent", "percentage", "pct", "rate"})
# A document's total may be repeated on every line, next to the discount of the line only.
_NOT_AN_AMOUNT_OF_THE_ROW = frozenset({"currency", "total", "subtotal", "sum"})
# Swiss amounts are rounded to five centimes, each of the two on its own.
ROUNDING = 0.05
HALF_A_PERCENT = 0.5


class DiscountedAmounts(BaseModel):
    """The columns holding one amount before and after a discount. The model that reads an invoice without a printed
    amount before discount now and then fills in the amount after it, the hourly rate or a total, and a correct
    invoice was then reported as wrong. The discount printed next to it tells such a value apart."""

    before: Annotated[int, Field(description="Position of the amount before discount.")]
    after: Annotated[int, Field(description="Position of the amount after discount.")]
    rate: Annotated[int | None, Field(description="Position of the discount in percent; none without one column.")]

    @classmethod
    def among(cls, columns: Annotated[list[str], "The table's column headers"]) -> Self | None:
        """None unless exactly one amount stands in the table both before and after discount."""
        words = [frozenset(_WORD.findall(column.casefold())) for column in columns]
        pairs = [
            (before, after)
            for before, before_words in enumerate(words)
            for after, after_words in enumerate(words)
            if not before_words & _NOT_AN_AMOUNT_OF_THE_ROW and cls._same_amount(before_words, after_words)
        ]
        if len(pairs) != 1:
            return None
        rates = [
            index
            for index, named in enumerate(words)
            if "discount" in named and named & _RATE_WORDS and not named & {"before", "after"}
        ]
        return cls(before=pairs[0][0], after=pairs[0][1], rate=rates[0] if len(rates) == 1 else None)

    @staticmethod
    def _same_amount(before: frozenset[str], after: frozenset[str]) -> bool:
        """ "Gross amount before discount" and "net amount after discount" are one amount twice; "unit price before
        discount" and "amount after discount" are not, nor is a net amount before it and a gross one, with tax, after
        it."""
        if not {"before", "discount"} <= before or not {"after", "discount"} <= after:
            return False
        named_before, named_after = before - {"before"}, after - {"after"}
        return named_before == named_after or named_before - {"gross"} == named_after - {"net"}

    def contradiction(self, row: list[RecordValue]) -> str | None:
        """The three figures as read, where the discount does not lead from the first amount to the second."""
        if self.rate is None:
            return None
        before, rate, after = (self._number(row[index]) for index in (self.before, self.rate, self.after))
        if before is None or rate is None or after is None or self._explained(before, rate, after):
            return None
        return f"{TableNumber.written(before)} − {TableNumber.written(abs(rate))} % ≠ {TableNumber.written(after)}"

    @staticmethod
    def _explained(before: float, rate: float, after: float) -> bool:
        """A negative percentage is a discount written with its sign, or a surcharge."""
        return DiscountedAmounts._adds_up(before, abs(rate), after) or (
            rate < 0 and abs(before * (1 + abs(rate) / 100) - after) <= ROUNDING
        )

    @staticmethod
    def _adds_up(before: float, rate: float, after: float) -> bool:
        """A discount of 20 % may be read as 20 or 0.2, and may itself be printed rounded."""
        _, _, decimals = TableNumber.written(rate).partition(".")
        half_a_digit = 0.5 * 10 ** -len(decimals)
        rates = [(rate, half_a_digit)]
        if rate <= 1:
            rates.append((rate * 100, min(half_a_digit * 100, HALF_A_PERCENT)))
        return any(
            abs(before * (1 - percent / 100) - after) <= ROUNDING + abs(before) * rounding / 100
            for percent, rounding in rates
        )

    @staticmethod
    def _number(value: RecordValue) -> float | None:
        return None if value is None or isinstance(value, bool) else TableNumber.parse(str(value).rstrip("% "))
