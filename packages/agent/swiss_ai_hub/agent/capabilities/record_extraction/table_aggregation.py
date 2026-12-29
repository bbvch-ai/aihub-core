import time
import unicodedata
from typing import Annotated

import regex
from swiss_ai_hub.core.generative_ai import NormalizedDate

from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition, TableOperator
from swiss_ai_hub.agent.capabilities.record_extraction.table_date import TableDate
from swiss_ai_hub.agent.capabilities.record_extraction.table_measure import TableMeasure
from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber
from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import EMPTY, TableUnitColumns

# The model reads the result whole: more groups than this still count in the last line, but are not listed.
MAX_GROUPS = 50
MAX_GROUP_COLUMNS = 3
MAX_MEASURES = 6
# When no row meets the conditions, this many of the condition column's values show how the table spells them.
VALUES_SHOWN = 15
# A pattern comes from the model, whose arguments a document's text can steer: one that backtracks without end is
# stopped after this long over the whole table rather than holding the agent's event loop.
PATTERN_SECONDS = 2.0
MAX_PATTERN_LENGTH = 500
# A count names the conditions it is for: a model that counted nine topics one call each gave six counts to the wrong
# topic. Values are cut, so a long pattern cannot push the figures out of a result the loop caps.
CONDITION_VALUE_SHOWN = 100
CONDITIONS_SHOWN = 400

type Row = list[str]
type Figure = tuple[TableMeasure, int | None]
type Bound = float | NormalizedDate
type Dates = dict[str, NormalizedDate | None]
type Condition = tuple[int, TableCondition, regex.Pattern[str] | None, Bound | None]
_COMPARISONS = ("above", "at_least", "below", "at_most")
_EQUALITY_OPERATORS = ("equals", "not_equals")


class TableAggregation:
    """Counts, sums and other figures over every row of an extracted table, computed by code. The model reads only a
    table's first rows, so a figure it worked out itself covered those rows only; a 74-sheet workbook was answered
    with 18 pieces where its rows held 552."""

    @staticmethod
    def report(
        columns: list[str],
        rows: list[Row],
        measures: list[TableMeasure],
        group_by: list[str],
        where: list[TableCondition],
        matched: Annotated[
            list[Row] | None,
            "The rows that meet `where`, when the caller filtered them already, so patterns run once per "
            "call within one time budget",
        ] = None,
    ) -> str:
        keys, figures = TableAggregation.resolved(columns, measures, group_by)
        matching = TableAggregation.matching(columns, rows, where) if matched is None else matched
        met = f", {len(matching)} meet the conditions ({TableAggregation._named(where)})." if where else "."
        lines = [f"{len(rows)} rows in the table{met}"]
        if not matching:
            return "\n".join([*lines, *TableAggregation._spellings(columns, rows, where)])
        splits = TableAggregation._splits(columns, rows, matching, figures)
        spelled = {key for key in keys if TableUnitColumns.holds(columns, rows, key)}
        for number, (units, part) in enumerate(splits.items()):
            lines.extend([""] if number else [])
            lines.extend(TableAggregation._table(columns, matching, keys, part, list(units), spelled))
        lines.extend(TableAggregation._left_out(columns, matching, figures))
        lines.extend(TableAggregation._per_unit(columns, list(splits)))
        return "\n".join(lines)

    @staticmethod
    def _splits(
        columns: list[str], rows: list[Row], matching: list[Row], figures: list[Figure]
    ) -> dict[tuple[int, ...], list[Figure]]:
        """The figures by the currency or unit columns the matching rows hold several values of and each is split by:
        its own only, so net, VAT and gross with a currency each are given in a table each. Grouped by every one of
        them together, a VAT left without a currency split the net amounts in CHF into two lines the model had to add
        up. A count adds rows, never amounts, and goes with the first amount's table."""
        amounts = list(dict.fromkeys(index for _, index in figures if index is not None))
        split = TableUnitColumns.per_amount(columns, rows, amounts, matching) if amounts else {}
        first = tuple(split[amounts[0]]) if amounts else ()
        splits: dict[tuple[int, ...], list[Figure]] = {}
        for measure, index in figures:
            splits.setdefault(first if index is None else tuple(split[index]), []).append((measure, index))
        return splits

    @staticmethod
    def _per_unit(columns: list[str], splits: list[tuple[int, ...]]) -> list[str]:
        units = list(dict.fromkeys(unit for split in splits for unit in split))
        if not units:
            return []
        named = ", ".join(columns[index] for index in units)
        per = named if len(splits) == 1 else "its own currency or unit column"
        return [
            f"These rows hold amounts in several currencies or units ({named}), so every figure is given per {per} "
            "and none adds them together: answer with one total per currency or unit, never with one added up."
        ]

    @staticmethod
    def _named(where: list[TableCondition]) -> str:
        named = " and ".join(
            f'{c.column} {c.operator} "{TableAggregation._shortened(c.value, CONDITION_VALUE_SHOWN)}"' for c in where
        )
        return TableAggregation._shortened(named, CONDITIONS_SHOWN)

    @staticmethod
    def _shortened(text: str, characters: int) -> str:
        return text if len(text) <= characters else text[: characters - 1] + "…"

    @staticmethod
    def resolved(
        columns: list[str], measures: list[TableMeasure], group_by: list[str]
    ) -> tuple[list[int], list[Figure]]:
        """The group and measure columns, checked before any row is filtered: a wrong name or measure fails at once,
        not after the conditions spent their time over the whole table."""
        TableAggregation._check(measures, group_by)
        keys = [TableAggregation.column_index(columns, name) for name in group_by]
        figures = [(measure, TableAggregation._measure_index(columns, measure)) for measure in measures]
        return keys, figures

    @staticmethod
    def matching(columns: list[str], rows: list[Row], where: list[TableCondition]) -> list[Row]:
        return [row for _, row in TableAggregation.filtered(columns, rows, where)[0]]

    @staticmethod
    def filtered(
        columns: list[str], rows: list[Row], where: list[TableCondition]
    ) -> tuple[
        list[tuple[int, Row]],
        Annotated[
            list[tuple[int, str]],
            "For each row left out only because its date cannot be compared: the column, and what its cell holds",
        ],
    ]:
        """The rows meeting every condition, each with its number in the table, from 1, and those without a clear date.
        Both in one pass, so patterns run once per call within one time budget."""
        named = [(TableAggregation.column_index(columns, condition.column), condition) for condition in where]
        patterns = [TableAggregation._pattern(condition) for _, condition in named]
        # Read once per distinct cell and before the time for patterns starts: reading the dates of a large table
        # takes longer than a pattern may.
        dates = {
            index: {cell: TableDate.parse(cell) for cell in {row[index] for row in rows}}
            for index in {index for index, condition in named if TableAggregation._compares_dates(condition)}
        }
        conditions = [
            (index, condition, pattern, TableAggregation._bound(condition, dates.get(index, {})))
            for (index, condition), pattern in zip(named, patterns, strict=True)
        ]
        units = {
            index
            for index, condition in named
            if condition.operator in _EQUALITY_OPERATORS and TableUnitColumns.holds(columns, rows, index)
        }
        deadline = time.monotonic() + PATTERN_SECONDS
        met: list[tuple[int, Row]] = []
        undated: list[tuple[int, str]] = []
        for number, row in enumerate(rows, start=1):
            meets, undecided = TableAggregation._verdict(row, conditions, dates, units, deadline)
            if meets:
                met.append((number, row))
            elif undecided is not None:
                undated.append((undecided, row[undecided]))
        return met, undated

    @staticmethod
    def _verdict(
        row: Row, conditions: list[Condition], dates: dict[int, Dates], units: set[int], deadline: float
    ) -> tuple[bool, Annotated[int | None, "The first column whose date alone keeps the row from being decided"]]:
        undecided = None
        for index, condition, pattern, bound in conditions:
            meets = (
                TableDate.meets(dates[index][row[index]], condition.operator, bound)
                if isinstance(bound, NormalizedDate)
                else TableAggregation._meets(row[index], condition, pattern, bound, deadline, index in units)
            )
            if meets is False:
                return False, None
            if meets is None and undecided is None:
                undecided = index
        return undecided is None, undecided

    @staticmethod
    def column_index(columns: list[str], name: str) -> int:
        """The column a model named, as the table shows it or as its field ("item_name" for "Item name")."""
        wanted = TableAggregation.folded(name.replace("_", " "))
        for index, column in enumerate(columns):
            if TableAggregation.folded(column) == wanted:
                return index
        raise LookupError(f"The table has no column '{name}'. Its columns: {', '.join(columns)}.")

    @staticmethod
    def folded(text: str) -> str:
        """Text as conditions and groups compare it: "Lancôme  Toner" and "lancome toner" are the same product."""
        return TableUnitColumns.folded(text)

    @staticmethod
    def _unaccented(text: str) -> str:
        """Accents taken off and nothing else, so a regular expression keeps its meaning ("\\S" is not "\\s")."""
        decomposed = unicodedata.normalize("NFKD", text)
        return "".join(character for character in decomposed if not unicodedata.combining(character))

    @staticmethod
    def _check(measures: list[TableMeasure], group_by: list[str]) -> None:
        if not measures or len(measures) > MAX_MEASURES:
            raise ValueError(f"Ask for between 1 and {MAX_MEASURES} measures.")
        if len(group_by) > MAX_GROUP_COLUMNS:
            raise ValueError(f"Group by at most {MAX_GROUP_COLUMNS} columns.")
        if any(measure.function != "count" and not measure.column for measure in measures):
            raise ValueError("Every measure but count needs the column it is computed over.")

    @staticmethod
    def _measure_index(columns: list[str], measure: TableMeasure) -> int | None:
        if measure.function == "count" or measure.column is None:
            return None
        return TableAggregation.column_index(columns, measure.column)

    @staticmethod
    def _pattern(condition: TableCondition) -> regex.Pattern[str] | None:
        """A pattern condition compiled once per call, so an invalid one fails before any row is read."""
        if condition.operator not in ("matches", "not_matches"):
            return None
        if len(condition.value) > MAX_PATTERN_LENGTH:
            raise ValueError(f"The pattern is longer than {MAX_PATTERN_LENGTH} characters; write a shorter one.")
        try:
            return regex.compile(TableAggregation._unaccented(condition.value), regex.IGNORECASE | regex.FULLCASE)
        except regex.error as compile_error:
            raise ValueError(f"'{condition.value}' is no valid regular expression: {compile_error}.") from compile_error

    @staticmethod
    def _found(pattern: regex.Pattern[str], text: str, deadline: float) -> bool:
        try:
            return pattern.search(text, timeout=max(deadline - time.monotonic(), 0.0), concurrent=True) is not None
        except TimeoutError as timeout_error:
            raise ValueError(
                f"The pattern took longer than {PATTERN_SECONDS:g} seconds over the table; write a simpler one."
            ) from timeout_error

    @staticmethod
    def _meets(
        cell: str,
        condition: TableCondition,
        pattern: regex.Pattern[str] | None,
        bound: float | None,
        deadline: float,
        unit: Annotated[bool, "Whether the cell is of a currency or unit column"],
    ) -> bool:
        operator = condition.operator
        if bound is not None:
            return TableAggregation._compares(cell, operator, bound)
        text = TableAggregation.folded(cell)
        if pattern is not None:
            found = TableAggregation._found(pattern, text, deadline)
            return found if operator == "matches" else not found
        value = TableAggregation.folded(condition.value)
        match operator:
            case "contains":
                return value in text
            case "not_contains":
                return value not in text
            case "equals":
                return TableAggregation._same(text, value, unit)
            case _:
                return not TableAggregation._same(text, value, unit)

    @staticmethod
    def _same(text: str, value: str, unit: bool) -> bool:
        """Numbers by value: a number field is stored as a float, so a quantity of 2 reads "2.0" and `equals 2` meant
        it; a currency or unit in any of its spellings, so `equals CHF` also meets the rows written "Fr."; other text
        as written, so the department H is not HR."""
        number, wanted = TableNumber.parse(text), TableNumber.parse(value)
        if number is not None and wanted is not None:
            return number == wanted
        return TableUnitColumns.canonical(text) == TableUnitColumns.canonical(value) if unit else text == value

    @staticmethod
    def _compares_dates(condition: TableCondition) -> bool:
        return condition.operator in _COMPARISONS and TableDate.parse(condition.value) is not None

    @staticmethod
    def _bound(
        condition: TableCondition, dates: Annotated[Dates, "What each distinct cell of the column holds"]
    ) -> Bound | None:
        """The number or date a comparison is with, read once per call. A bare year and a rate such as 1.9512 are both:
        such a value is a date only in a column that holds dates and no other numbers, and only when it or a cell is
        certain to be one or all of them are months of our time, or a column of rates would be compared as months."""
        if condition.operator not in _COMPARISONS:
            return None
        number, day = TableNumber.parse(condition.value), TableDate.parse(condition.value)
        if number is None and day is None:
            raise ValueError(
                f"'{condition.value}' is no number or date to compare {condition.column} with. Write a date as "
                "YYYY-MM-DD."
            )
        if number is None or day is None:
            return day if number is None else number
        dated = [cell for cell, held in dates.items() if held is not None]
        other_numbers = any(held is None and TableNumber.parse(cell) is not None for cell, held in dates.items())
        certain = (
            TableDate.certainly_written(condition.value)
            or any(TableNumber.parse(cell) is None or TableDate.is_padded_month(cell) for cell in dated)
            or TableDate.are_months_of_our_time([condition.value, *dated])
        )
        return day if dated and certain and not other_numbers else number

    @staticmethod
    def _compares(cell: str, operator: TableOperator, bound: float) -> bool:
        number = TableNumber.parse(cell)
        if number is None:
            return False
        match operator:
            case "above":
                return number > bound
            case "at_least":
                return number >= bound
            case "below":
                return number < bound
            case _:
                return number <= bound

    @staticmethod
    def _table(
        columns: list[str],
        rows: list[Row],
        asked: list[int],
        figures: list[Figure],
        units: Annotated[list[int], "Currency or unit columns the rows hold several values of: grouped by too"],
        spelled: Annotated[set[int], "Those of the asked columns that hold currencies or units"],
    ) -> list[str]:
        keys = [*asked, *(index for index in units if index not in asked)]
        header = [*(columns[index] for index in keys), *(TableAggregation._label(columns, f) for f in figures)]
        lines = [TableAggregation._line(header), TableAggregation._line(["---"] * len(header))]
        if not keys:
            return [*lines, TableAggregation._line(TableAggregation._written(rows, figures))]
        groups = TableAggregation._groups(rows, keys, spelled.union(units))
        groups.sort(key=lambda group: TableAggregation._first_value(group[1], figures), reverse=True)
        for names, members in groups[:MAX_GROUPS]:
            lines.append(TableAggregation._line([*names, *TableAggregation._written(members, figures)]))
        totals = TableAggregation._totals(rows, keys, figures, units) if len(keys) > len(units) else []
        lines.extend(totals)
        if len(groups) > MAX_GROUPS:
            lines.append(f"{len(groups) - MAX_GROUPS} more groups are not listed; {TableAggregation._counted(totals)}")
        return lines

    @staticmethod
    def _counted(totals: list[str]) -> str:
        if not totals:
            return "no line above counts them, since the groups are the currencies or units themselves."
        return "the lines for all rows count them too." if len(totals) > 1 else "the last line counts them too."

    @staticmethod
    def _totals(rows: list[Row], keys: list[int], figures: list[Figure], units: list[int]) -> list[str]:
        """The figures over all rows: one line, or one per currency or unit, since a total adding CHF to EUR is no
        figure at all."""
        padding = [""] * (len(keys) - 1)
        if not units:
            return [
                TableAggregation._line([f"All {len(rows)} rows", *padding, *TableAggregation._written(rows, figures)])
            ]
        lines = []
        for names, members in TableAggregation._groups(rows, units, set(units)):
            label = f"All {len(members)} {' · '.join(names)} rows"
            lines.append(TableAggregation._line([label, *padding, *TableAggregation._written(members, figures)]))
        return lines

    @staticmethod
    def _groups(rows: list[Row], keys: list[int], units: set[int]) -> list[tuple[list[str], list[Row]]]:
        """Rows grouped by their folded values, each group named as its first row spells it. Only in a currency or
        unit column are the spellings of one currency or unit a group, named by its code: read so in any column, the
        canton FR was shown as CHF and the departments HR and H were one."""
        groups: dict[tuple[str, ...], tuple[list[str], list[Row]]] = {}
        for row in rows:
            key = tuple(
                TableUnitColumns.canonical(row[index]) if index in units else TableAggregation.folded(row[index])
                for index in keys
            )
            names = [
                TableUnitColumns.label(row[index]) if index in units else row[index].strip() or EMPTY for index in keys
            ]
            groups.setdefault(key, (names, []))[1].append(row)
        return list(groups.values())

    @staticmethod
    def _first_value(rows: list[Row], figures: list[Figure]) -> float:
        value = TableAggregation._value(rows, *figures[0])
        return float("-inf") if value is None else value

    @staticmethod
    def _written(rows: list[Row], figures: list[Figure]) -> list[str]:
        values = (TableAggregation._value(rows, measure, index) for measure, index in figures)
        return ["" if value is None else TableNumber.written(value) for value in values]

    @staticmethod
    def _value(rows: list[Row], measure: TableMeasure, index: int | None) -> float | None:
        if index is None:
            return float(len(rows))
        numbers = [number for row in rows if (number := TableNumber.parse(row[index])) is not None]
        if not numbers:
            return None
        match measure.function:
            case "sum":
                return sum(numbers)
            case "min":
                return min(numbers)
            case "max":
                return max(numbers)
            case _:
                return sum(numbers) / len(numbers)

    @staticmethod
    def _label(columns: list[str], figure: Figure) -> str:
        measure, index = figure
        return "Rows" if index is None else f"{measure.function.capitalize()} of {columns[index]}"

    @staticmethod
    def _left_out(columns: list[str], rows: list[Row], figures: list[Figure]) -> list[str]:
        """Rows a figure could not use, said aloud: a quantity written as text is missing from its sum."""
        notes = []
        for index in dict.fromkeys(index for _, index in figures if index is not None):
            missing = sum(1 for row in rows if TableNumber.parse(row[index]) is None)
            if missing:
                notes.append(f"{missing} of these rows have no number in {columns[index]} and are left out of it.")
        return notes

    @staticmethod
    def _spellings(columns: list[str], rows: list[Row], where: list[TableCondition]) -> list[str]:
        """No row met the conditions: how the table spells the first text condition's column, to try again with; a
        comparison with a number or date has no spelling to correct."""
        texts = [condition for condition in where if condition.operator not in _COMPARISONS]
        if not texts or not rows:
            return []
        index = TableAggregation.column_index(columns, texts[0].column)
        values = list(dict.fromkeys(row[index].strip() for row in rows if row[index].strip()))
        return [f"No row meets the conditions. Values in {columns[index]}: {'; '.join(values[:VALUES_SHOWN])}"]

    @staticmethod
    def _line(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"
