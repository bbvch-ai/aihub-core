import json
from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import EMPTY

# Groups left out are asked for by the values of one column; more values than this would take too many calls.
MAX_CALLS_NAMED = 6
# Values longer than this together are not named: three clauses of 3,400 characters took the room of the groups.
MAX_CHARACTERS_NAMED = 400
# More lines for all rows than this are written once in a result, not under every table: three currencies by six units
# took 56 lines, and 1 of 360 groups was listed.
MAX_TOTALS_REPEATED = 8


class GroupTable(BaseModel):
    """The figures of a table's groups, largest first, computed once and written at any length: how many groups fit a
    result is found by writing it several times."""

    header: Annotated[list[str], Field(description="The grouped columns and the figures.")]
    grouped_by: Annotated[list[str], Field(description="The grouped columns, currencies and units included.")]
    groups: Annotated[
        list[list[str]],
        Field(description="Every group, by the values an `equals` condition finds it with in `grouped_by`."),
    ]
    written: Annotated[list[str], Field(description="The groups' lines, as many as any result could hold.")]
    totals: Annotated[list[str], Field(description="The lines over all rows.")]
    alone: Annotated[
        str | None, Field(description="The column, when it is listed on its own beside groups by several.")
    ] = None

    @property
    def complete(self) -> bool:
        return len(self.written) == len(self.groups)

    @property
    def has_many_totals(self) -> bool:
        return len(self.totals) > MAX_TOTALS_REPEATED

    @property
    def _totals_stand_below(self) -> bool:
        """The groups by all columns follow the single columns, over the same rows and so with the same totals."""
        return self.alone is not None and self.has_many_totals

    def lines(self, limit: Annotated[int, "How many groups are listed"]) -> list[str]:
        """That groups are left out stands before the table: at its end, a model overlooked it, filled the cells of the
        27 groups missing from a list of 225 with 0 or a guess and gave 37 of 45 suppliers a wrong total."""
        listed = self.written[:limit]
        totals = [] if self._totals_stand_below else self.totals
        table = [GroupTable.line(self.header), GroupTable.line(["---"] * len(self.header)), *listed, *totals]
        left_out = len(self.groups) - len(listed)
        if not left_out:
            return table
        return [
            f"Only {len(listed)} of {len(self.groups)} groups are listed here, {left_out} more groups are not listed; "
            f"{self._counted()} They hold rows: never give one as 0, as missing or as a guess. "
            f"{self._listed_by(len(listed))}",
            *table,
        ]

    @staticmethod
    def line(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"

    def _counted(self) -> str:
        if not self.totals:
            return "no line counts them, since the groups are the currencies or units themselves."
        if self._totals_stand_below:
            return "the lines for all rows, written once under the groups by all columns, count them too."
        return (
            "the lines for all rows count them too."
            if len(self.totals) > 1
            else "the line for all rows counts them too."
        )

    def _listed_by(self, limit: int) -> str:
        """The calls that list the groups left out. Told only that ten more groups exist, a model filled their cells
        of a supplier by period table with figures of its own. A column with one value in every group is never named:
        a condition on it, often one the call already has, would return the same groups."""
        if self.alone is not None:
            return f"To list more of them, make the same call again grouped by {self.alone} only."
        candidates = [
            (name, list(dict.fromkeys(values[limit:])))
            for name, values in zip(self.grouped_by, zip(*self.groups, strict=True), strict=True)
            if len(set(values)) > 1
        ]
        few = [(column, values) for column, values in candidates if GroupTable._can_be_named(values)]
        if len(self.grouped_by) < 2 or not few:
            return "To list them, call again with conditions."
        column, values = min(few, key=lambda candidate: len(candidate[1]))
        return (
            f"To list them, make the same call again with this condition added: {column} equals, once for each of: "
            f"{GroupTable._quoted(values)}, side by side."
        )

    @staticmethod
    def _can_be_named(values: list[str]) -> bool:
        if len(values) > MAX_CALLS_NAMED or EMPTY in values:
            return False
        return len(GroupTable._quoted(values)) <= MAX_CHARACTERS_NAMED

    @staticmethod
    def _quoted(values: list[str]) -> str:
        return ", ".join(json.dumps(value, ensure_ascii=False) for value in values)
