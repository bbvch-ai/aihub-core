from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.capabilities.record_extraction.group_table import GroupTable

# The shortest line of a group, "| a | 1 |", takes this many tokens.
LEAST_TOKENS_PER_LINE = 6
# Groups that do not all fit take at most this share of a result. Listing 198 of 225, a model took the list for all of
# them; from a short list it asked for the others with the conditions the result names.
SHARE_OF_A_CUT_LIST = 0.25


class AggregationLists(BaseModel):
    """The tables one aggregation returns, listing as many groups as the tokens of a result hold. A fixed limit of 50
    left 10 of 60 groups out of a result with room for them: a model added up the 50 it saw and gave a supplier 146
    contracts instead of 152, though the total stood in the result."""

    per_column: Annotated[
        list[tuple[str, list[GroupTable]]],
        Field(description="For a grouping by several columns, each column on its own under its title."),
    ]
    together: Annotated[list[GroupTable], Field(description="The groups asked for, a table per currency or unit.")]
    together_title: Annotated[str, Field(description="Stands above `together` when columns come before it.")]

    @staticmethod
    def most_lines(tokens: int) -> int:
        """More lines than this never fit, so they need not be written."""
        return max(tokens // LEAST_TOKENS_PER_LINE, 1)

    def fitted(
        self,
        before: Annotated[list[str], "The lines that stand before the tables"],
        tokens: Annotated[int, "How many tokens the result may take"],
        counter: Annotated[Callable[[str], list[int]], "The tokenizer the loop caps a result with"],
    ) -> str:
        """Every group; else first the values of the single columns, whose totals a model otherwise adds up itself, then
        a short list of the groups in the room they leave. One line of each is returned even where it does not fit, for
        the loop to cut."""
        most = AggregationLists.most_lines(tokens)
        every_value = sum(len(table.groups) for _, tables in self.per_column for table in tables)

        def written(values: int, groups: int) -> str:
            return "\n".join([*before, *self._lines(values, groups)])

        def fits(text: str, room: float = tokens) -> bool:
            return len(counter(text)) <= room

        if all(table.complete for table in self.together) and fits(whole := written(every_value, most)):
            return whole
        values = every_value
        if not fits(written(every_value, 1)):
            values = AggregationLists._largest(most, lambda number: fits(written(number, 1))) or 1

        def fits_as_a_cut_list(groups: int) -> bool:
            short = fits("\n".join(self._together(groups)), tokens * SHARE_OF_A_CUT_LIST)
            return short and fits(written(values, groups))

        return written(values, AggregationLists._largest(most, fits_as_a_cut_list) or 1)

    @staticmethod
    def _largest(most: int, fits: Callable[[int], bool]) -> int:
        """0 when not even one fits."""
        found = 0
        while found < most:
            middle = (found + most + 1) // 2
            if fits(middle):
                found = middle
            else:
                most = middle - 1
        return found

    def _together(self, groups: Annotated[int, "How many groups each table lists"]) -> list[str]:
        return AggregationLists._apart([table.lines(groups) for table in self.together])

    def _lines(
        self,
        values: Annotated[int, "How many lines the lists per single column share"],
        groups: Annotated[int, "How many groups each table of `together` lists"],
    ) -> list[str]:
        lines = []
        if self.per_column:
            limits = iter(
                AggregationLists._shared(
                    [len(table.groups) for _, tables in self.per_column for table in tables], values
                )
            )
            lines.append(
                "Each column comes on its own first: take every total, average and number of values from its lines and "
                "from the lines for all rows, never by adding up or counting groups yourself. For a figure no line "
                "gives, call again."
            )
            for title, tables in self.per_column:
                lines.extend(["", title, *AggregationLists._apart([table.lines(next(limits)) for table in tables])])
            lines.extend(["", self.together_title])
        return [*lines, *self._together(groups)]

    @staticmethod
    def _apart(tables: list[list[str]]) -> list[str]:
        return [line for number, table in enumerate(tables) for line in ([""] if number else []) + table]

    @staticmethod
    def _shared(
        lengths: Annotated[list[int], "How many groups each list has"],
        room: Annotated[int, "How many lines the lists share"],
    ) -> list[int]:
        """The lines shared so that a short list leaves its lines to the longer ones: in equal parts, the totals of 45
        suppliers were cut to 25 beside 5 notice periods, though all of them fit."""
        limits = [0] * len(lengths)
        for position, index in enumerate(sorted(range(len(lengths)), key=lengths.__getitem__)):
            limits[index] = min(lengths[index], room // (len(lengths) - position))
            room -= limits[index]
        return limits
