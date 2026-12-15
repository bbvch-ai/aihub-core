from swiss_ai_hub.core.generative_ai import RecordValue

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber


class ExtractionColumnSums:
    """The sum of every number column over all rows of a table. The model reads only the table's first rows, so a
    count or a total it worked out itself covered those rows only: a 74-sheet workbook was answered with 18 pieces
    where its rows held 552."""

    @staticmethod
    def of(columns: list[str], rows: list[list[RecordValue]]) -> list[tuple[str, str]]:
        """Each column whose values are all numbers, with their sum; a column holding any text is left out, since
        adding what a document wrote as "12 pcs" would silently leave its rows out."""
        sums: list[tuple[str, str]] = []
        for index, column in enumerate(columns):
            present = [row[index] for row in rows if row[index] is not None and str(row[index]).strip() != ""]
            numbers = [value for value in present if isinstance(value, int | float) and not isinstance(value, bool)]
            if numbers and len(numbers) == len(present):
                sums.append((column, TableNumber.written(sum(numbers))))
        return sums
