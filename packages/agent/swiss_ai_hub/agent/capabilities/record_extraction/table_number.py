import re

# A number as Python writes it into a CSV cell (2.5, -3, 1e-05); anything else ("12 pcs", "1'200") is text,
# never guessed at.
_PLAIN_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
# Enough decimals for money and measures, few enough that float noise (0.1 + 0.2) never shows.
DECIMALS = 6


class TableNumber:
    """Numbers in an extracted table: read from a cell's text, and written back without float noise."""

    @staticmethod
    def parse(cell: str) -> float | None:
        text = cell.strip()
        return float(text) if _PLAIN_NUMBER.fullmatch(text) else None

    @staticmethod
    def written(value: float) -> str:
        rounded = round(value, DECIMALS)
        return str(int(rounded)) if float(rounded).is_integer() else str(rounded)
