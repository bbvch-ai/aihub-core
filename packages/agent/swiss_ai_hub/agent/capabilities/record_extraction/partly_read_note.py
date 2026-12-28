from typing import Annotated


class PartlyReadNote:
    """What a model must pass on when documents of a table were read only in part. Said with every result the table's
    rows or figures come from, not once with the extraction: a model computing in code answered from the code's output
    alone, gave figures over a third of the rows as complete and said the missing days had no data."""

    _PASS_ON = (
        "say in your answer that a document was read only in part, so rows may be missing and no figure, average or "
        "chart over the table covers the whole document. A row, day or value the table does not hold may still be in "
        "the document: never say that it does not exist. Place a change of a value between the last row with the old "
        "value and the first row with the new one ('between 3 May and 6 May'), never from a date on: it may lie in "
        "rows that were not read."
    )

    @staticmethod
    def of_table() -> str:
        return f"**The table may be incomplete:** {PartlyReadNote._PASS_ON}"

    @staticmethod
    def of_extraction(code_runs: Annotated[bool, "Whether the model may run code, which reads attached files"]) -> str:
        note = PartlyReadNote.of_table()
        if not code_runs:
            return note
        return (
            f"{note} Code can read a spreadsheet or CSV file whole, but only one attached to this conversation. When "
            "the document read in part is such a file and is attached, compute from the attached file instead of this "
            "table; when it is not attached, tell the user that attaching it here gives figures over all its rows."
        )

    @staticmethod
    def of_code(tables: Annotated[list[str], "The files of the tables read in part, as the sandbox names them"]) -> str:
        """Conditional, since a command does not show which files its script opened."""
        if not tables:
            return ""
        return (
            f"\nIf this used {' or '.join(tables)}, the result may be incomplete: {PartlyReadNote._PASS_ON} When the "
            "document is a spreadsheet or CSV file, also tell the user that attaching it here gives figures over all "
            "its rows."
        )
