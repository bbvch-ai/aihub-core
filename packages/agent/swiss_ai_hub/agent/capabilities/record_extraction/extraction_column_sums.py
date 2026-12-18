from swiss_ai_hub.core.generative_ai import RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber
from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import TableUnitColumns

_EMPTY = "(empty)"


class ExtractionColumnSums:
    """The sum of every number column over all rows of a table. The model reads only the table's first rows, so a
    count or a total it worked out itself covered those rows only: a 74-sheet workbook was answered with 18 pieces
    where its rows held 552."""

    @staticmethod
    def of(columns: list[str], rows: list[list[RecordValue]]) -> list[tuple[str, str]]:
        """Each column whose values are all numbers, with their sum; a column holding any text is left out, since
        adding what a document wrote as "12 pcs" would silently leave its rows out. Where the rows hold several
        currencies or units, each sum is given per currency or unit: one figure adding CHF to EUR was quoted to the
        user as the grand total."""
        texts = ExtractionColumnSums._texts(rows)
        split = ExtractionColumnSums._split(columns, rows, texts)
        return [
            (columns[index], ExtractionColumnSums._written(rows, texts, index, units)) for index, units in split.items()
        ]

    @staticmethod
    def mixed_units(columns: list[str], rows: list[list[RecordValue]]) -> list[str]:
        """The columns whose currencies or units the sums are split by, for the model to be told."""
        split = ExtractionColumnSums._split(columns, rows, ExtractionColumnSums._texts(rows))
        return [columns[index] for index in dict.fromkeys(unit for units in split.values() for unit in units)]

    @staticmethod
    def _split(columns: list[str], rows: list[list[RecordValue]], texts: list[list[str]]) -> dict[int, list[int]]:
        return TableUnitColumns.per_amount(columns, texts, ExtractionColumnSums._number_columns(rows, len(columns)))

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
        for row, text in zip(rows, texts, strict=True):
            value = row[index]
            if not isinstance(value, int | float) or isinstance(value, bool):
                continue
            key = tuple(TableUnitColumns.folded(text[unit]) for unit in units)
            label = " · ".join(text[unit].strip() or _EMPTY for unit in units)
            label, total = totals.get(key, (label, 0.0))
            totals[key] = (label, total + value)
        if not units:
            return TableNumber.written(sum(total for _, total in totals.values()))
        return ", ".join(f"{TableNumber.written(total)} {label}" for label, total in totals.values())

    @staticmethod
    def _texts(rows: list[list[RecordValue]]) -> list[list[str]]:
        return [["" if value is None else str(value) for value in row] for row in rows]
