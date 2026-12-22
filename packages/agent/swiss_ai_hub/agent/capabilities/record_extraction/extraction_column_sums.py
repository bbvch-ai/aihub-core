from collections import Counter

from swiss_ai_hub.core.generative_ai import RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber
from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import TableUnitColumns

# A remark in the currency column is a group of its own; many of them would push the figures out of the summary.
MAX_UNITS_SHOWN = 30


class ExtractionColumnSums:
    """The sum of every number column over all rows of a table. The model reads only the table's first rows, so a
    count or a total it worked out itself covered those rows only: a 74-sheet workbook was answered with 18 pieces
    where its rows held 552."""

    @staticmethod
    def of(columns: list[str], rows: list[list[RecordValue]]) -> tuple[list[tuple[str, str]], list[str]]:
        """Each column whose values are all numbers, with their sum, and the columns whose currencies or units the
        sums are split by, for the model to be told. A column holding any text is left out, since adding what a
        document wrote as "12 pcs" would silently leave its rows out. Where the rows hold several currencies or units,
        each sum is given per currency or unit: one figure adding CHF to EUR was quoted to the user as the grand
        total. Both come from one pass, since the table is summed on the agent's event loop."""
        texts = ExtractionColumnSums._texts(rows)
        split = TableUnitColumns.per_amount(columns, texts, ExtractionColumnSums._number_columns(rows, len(columns)))
        sums = [
            (columns[index], ExtractionColumnSums._written(rows, texts, index, units)) for index, units in split.items()
        ]
        units = [columns[index] for index in dict.fromkeys(unit for units in split.values() for unit in units)]
        return sums, units

    @staticmethod
    def _number_columns(rows: list[list[RecordValue]], width: int) -> list[int]:
        numbered = []
        for index in range(width):
            present = [row[index] for row in rows if row[index] is not None and str(row[index]).strip() != ""]
            numbers = [value for value in present if isinstance(value, int | float) and not isinstance(value, bool)]
            if numbers and len(numbers) == len(present):
                numbered.append(index)
        return numbered

    @staticmethod
    def _written(rows: list[list[RecordValue]], texts: list[list[str]], index: int, units: list[int]) -> str:
        totals: dict[tuple[str, ...], tuple[str, float]] = {}
        counts: Counter[tuple[str, ...]] = Counter()
        for row, text in zip(rows, texts, strict=True):
            value = row[index]
            if not isinstance(value, int | float) or isinstance(value, bool):
                continue
            key = tuple(TableUnitColumns.canonical(text[unit]) for unit in units)
            label = " · ".join(TableUnitColumns.label(text[unit]) for unit in units)
            label, total = totals.get(key, (label, 0.0))
            totals[key] = (label, total + value)
            counts[key] += 1
        if not units:
            return TableNumber.written(sum(total for _, total in totals.values()))
        listed = {key for key, _ in counts.most_common(MAX_UNITS_SHOWN)}
        written = [f"{TableNumber.written(total)} {label}" for key, (label, total) in totals.items() if key in listed]
        more = len(totals) - len(listed)
        return ", ".join([*written, *([f"{more} more not listed"] if more else [])])

    @staticmethod
    def _texts(rows: list[list[RecordValue]]) -> list[list[str]]:
        return [["" if value is None else str(value) for value in row] for row in rows]
