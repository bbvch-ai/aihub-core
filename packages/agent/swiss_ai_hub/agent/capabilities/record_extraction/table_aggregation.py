import json
import sys
import time
import unicodedata
from collections.abc import Callable
from typing import Annotated

import regex

from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition
from swiss_ai_hub.agent.capabilities.record_extraction.table_measure import TableMeasure
from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber
from swiss_ai_hub.agent.capabilities.record_extraction.table_unit_columns import EMPTY, TableUnitColumns

# The model reads the result whole. Where every group does not fit it, only this many are listed; the others still
# count in the line for all rows.
MAX_GROUPS = 50
# Then shared by the lists per single column that come with groups of several, so the groups still fit a capped result.
MAX_SINGLE_VALUES = 50
# A list of more lines than this is not even tried whole: it would not fit, and writing it out takes seconds over a
# table of many thousand rows.
MAX_LINES_TRIED = 300
# Groups left out are asked for by the values of one column; more values than this would take too many calls.
MAX_CALLS_NAMED = 6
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
_NUMBER_OPERATORS = ("above", "at_least", "below", "at_most")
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
        notes: Annotated[list[str] | None, "What the caller knows the answer must pass on"] = None,
        fits: Annotated[
            Callable[[str], bool] | None, "Whether a result reaches the model whole; without it the lists are capped"
        ] = None,
    ) -> str:
        """Every group is listed where the result fits: with 10 of 60 left out, a model added up the 50 it saw and gave
        a supplier 146 contracts instead of 152, though the total stood in the result. What the answer must pass on
        stands before the tables, as the tool loop cuts a long result at its end."""
        keys, figures = TableAggregation.resolved(columns, measures, group_by)
        matching = TableAggregation.matching(columns, rows, where) if matched is None else matched
        met = f", {len(matching)} meet the conditions ({TableAggregation._named(where)})." if where else "."
        lines = [f"{len(rows)} rows in the table{met}"]
        if not matching:
            return "\n".join([*lines, *(notes or []), *TableAggregation._spellings(columns, rows, where)])
        splits = TableAggregation._splits(columns, rows, matching, figures)
        spelled = {key for key in keys if TableUnitColumns.holds(columns, rows, key)}
        lines.extend(TableAggregation._left_out(columns, matching, figures))
        lines.extend(TableAggregation._per_unit(columns, list(splits)))
        lines.extend(notes or [])
        for single_values, groups in TableAggregation._longer_lists(matching, keys) if fits else ():
            tables = TableAggregation._tables(columns, matching, keys, splits, spelled, single_values, groups)
            whole = "\n".join([*lines, *tables])
            if fits(whole):
                return whole
        tables = TableAggregation._tables(columns, matching, keys, splits, spelled, MAX_SINGLE_VALUES, MAX_GROUPS)
        return "\n".join([*lines, *tables])

    @staticmethod
    def _longer_lists(rows: list[Row], keys: list[int]) -> list[tuple[int, int]]:
        """How many values per single column and groups to list, in the order to try: everything, else every value of
        the single columns, whose totals a model otherwise adds up itself."""
        widest = max((len({row[key] for row in rows}) for key in keys), default=0)
        if widest > MAX_LINES_TRIED:
            return []
        only_values = (sys.maxsize, MAX_GROUPS)
        if len({tuple(row[key] for key in keys) for row in rows}) > MAX_LINES_TRIED:
            return [only_values]
        return [(sys.maxsize, sys.maxsize), only_values]

    @staticmethod
    def _tables(
        columns: list[str],
        rows: list[Row],
        keys: list[int],
        splits: dict[tuple[int, ...], list[Figure]],
        spelled: Annotated[set[int], "Those of the asked columns that hold currencies or units"],
        single_values: Annotated[int, "How many lines the lists per single column share"],
        groups: Annotated[int, "How many groups each table lists"],
    ) -> list[str]:
        lines = TableAggregation._per_single_column(columns, rows, keys, splits, spelled, single_values)
        for number, (units, part) in enumerate(splits.items()):
            lines.extend([""] if number else [])
            lines.extend(TableAggregation._table(columns, rows, keys, part, list(units), spelled, groups))
        return lines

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
    def _per_single_column(
        columns: list[str],
        rows: list[Row],
        asked: list[int],
        splits: dict[tuple[int, ...], list[Figure]],
        spelled: Annotated[set[int], "Those of the asked columns that hold currencies or units"],
        room: Annotated[int, "How many lines the lists share"],
    ) -> list[str]:
        """The figures per value of each column of a grouping by several. Given only the groups, a model added up the
        totals per notice period itself and gave 1,300 contracts for 1,200 rows, each group's count being right. They
        stand before the groups, so a result cut to the loop's cap loses groups rather than totals."""
        keys = list(dict.fromkeys(asked))
        if len(keys) < 2:
            return []
        wanted = {
            key: TableAggregation._single_column_splits(key, keys, TableAggregation._with_whole_count(splits))
            for key in keys
        }
        limits = TableAggregation._single_value_limits(
            {
                (key, units): len(TableAggregation._groups(rows, [key, *units], spelled.union(units)))
                for key, parts in wanted.items()
                for units in parts
            },
            room,
        )
        lines = [
            "Each column comes on its own first: take every total, average and number of values from its lines and "
            "from the lines for all rows, never by adding up or counting groups yourself. For a figure no line gives, "
            "call again."
        ]
        for key, parts in wanted.items():
            elsewhere = "" if parts else " Its figures stand below, per currency or unit."
            lines.extend(["", f"{TableAggregation._different_values(columns, rows, key, spelled)}{elsewhere}"])
            for number, (units, figures) in enumerate(parts.items()):
                lines.extend([""] if number else [])
                limit = limits[key, units]
                lines.extend(
                    TableAggregation._table(columns, rows, [key], figures, list(units), spelled, limit, alone=True)
                )
        return [*lines, "", f"Per {' and '.join(columns[key] for key in keys)} together:"]

    @staticmethod
    def _single_value_limits[Name](
        groups: Annotated[dict[Name, int], "How many groups each list per single column has"],
        room: Annotated[int, "How many lines the lists share"],
    ) -> dict[Name, int]:
        """The lines shared so that a short list leaves its lines to the longer ones: in equal parts, the
        totals of 45 suppliers were cut to 25 beside 5 notice periods, though all of them fit."""
        limits = {}
        for position, name in enumerate(sorted(groups, key=groups.__getitem__)):
            limits[name] = min(groups[name], room // (len(groups) - position))
            room -= limits[name]
        return limits

    @staticmethod
    def _with_whole_count(splits: dict[tuple[int, ...], list[Figure]]) -> dict[tuple[int, ...], list[Figure]]:
        """A count beside amounts in several currencies also over all of them: its lines per currency would be added
        up for the number of invoices of one vendor."""
        counts = [figure for units, part in splits.items() if units for figure in part if figure[1] is None]
        unsplit = [*counts, *splits.get((), [])]
        return {**({(): unsplit} if unsplit else {}), **{units: part for units, part in splits.items() if units}}

    @staticmethod
    def _single_column_splits(
        key: int, keys: list[int], splits: dict[tuple[int, ...], list[Figure]]
    ) -> dict[tuple[int, ...], list[Figure]]:
        """Without those that would repeat the lines for all rows of a currency, or the groups themselves."""
        return {
            units: part for units, part in splits.items() if key not in units and not {key, *units}.issuperset(keys)
        }

    @staticmethod
    def _different_values(columns: list[str], rows: list[Row], key: int, spelled: set[int]) -> str:
        filled = [row for row in rows if row[key].strip()]
        different = len(TableAggregation._groups(filled, [key], spelled))
        without = len(rows) - len(filled)
        said = f"Per {columns[key]} alone: {different} different value{'' if different == 1 else 's'}"
        if not without:
            return f"{said}."
        return f"{said}, and {without} row{'' if without == 1 else 's'} without one."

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
        return [row for _, row in TableAggregation.numbered_matching(columns, rows, where)]

    @staticmethod
    def numbered_matching(columns: list[str], rows: list[Row], where: list[TableCondition]) -> list[tuple[int, Row]]:
        """The rows meeting every condition, each with its number in the table, from 1."""
        conditions = [
            (TableAggregation.column_index(columns, condition.column), condition, TableAggregation._pattern(condition))
            for condition in where
        ]
        units = {
            index
            for index, condition, _ in conditions
            if condition.operator in _EQUALITY_OPERATORS and TableUnitColumns.holds(columns, rows, index)
        }
        deadline = time.monotonic() + PATTERN_SECONDS
        return [
            (number, row)
            for number, row in enumerate(rows, start=1)
            if all(
                TableAggregation._meets(row[index], c, pattern, deadline, index in units)
                for index, c, pattern in conditions
            )
        ]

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
        deadline: float,
        unit: Annotated[bool, "Whether the cell is of a currency or unit column"],
    ) -> bool:
        operator = condition.operator
        if operator in _NUMBER_OPERATORS:
            return TableAggregation._compares(cell, condition)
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
    def _compares(cell: str, condition: TableCondition) -> bool:
        bound = TableNumber.parse(condition.value)
        if bound is None:
            raise ValueError(f"'{condition.value}' is no number to compare {condition.column} with.")
        number = TableNumber.parse(cell)
        if number is None:
            return False
        match condition.operator:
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
        limit: Annotated[int, "How many groups are listed"],
        alone: Annotated[bool, "Whether this is a column on its own, beside the groups by several"] = False,
    ) -> list[str]:
        keys = [*asked, *(index for index in units if index not in asked)]
        header = [*(columns[index] for index in keys), *(TableAggregation._label(columns, f) for f in figures)]
        lines = [TableAggregation._line(header), TableAggregation._line(["---"] * len(header))]
        if not keys:
            return [*lines, TableAggregation._line(TableAggregation._written(rows, figures))]
        groups = TableAggregation._groups(rows, keys, spelled.union(units))
        groups.sort(key=lambda group: TableAggregation._first_value(group[1], figures), reverse=True)
        for names, members in groups[:limit]:
            lines.append(TableAggregation._line([*names, *TableAggregation._written(members, figures)]))
        totals = TableAggregation._totals(rows, keys, figures, units) if len(keys) > len(units) else []
        lines.extend(totals)
        if len(groups) > limit:
            header = [columns[index] for index in keys]
            hint = (
                TableAggregation._listed_by(header, [names for names, _ in groups], limit)
                if not alone or limit >= MAX_GROUPS
                else f"To list more of them, make the same call again grouped by {columns[asked[0]]} only."
            )
            lines.append(
                f"{len(groups) - limit} more groups are not listed; {TableAggregation._counted(totals)} They hold "
                f"rows: never give one as 0, as missing or as a guess. {hint}"
            )
        return lines

    @staticmethod
    def _listed_by(
        header: list[str],
        groups: Annotated[list[list[str]], "Every group, by its values in `header`"],
        limit: Annotated[int, "How many of them are listed"],
    ) -> str:
        """The calls that list the groups left out. Told only that ten more groups exist, a model filled their cells
        of a supplier by period table with figures of its own. A column with one value in every group is never named:
        a condition on it, often one the call already has, would return the same groups."""
        candidates = [
            (name, list(dict.fromkeys(values[limit:])))
            for name, values in zip(header, zip(*groups, strict=True), strict=True)
            if len(set(values)) > 1
        ]
        column, values = min(candidates, key=lambda candidate: len(candidate[1]))
        if len(header) < 2 or len(values) > MAX_CALLS_NAMED or EMPTY in values:
            return "To list them, call again with conditions."
        named = ", ".join(json.dumps(value, ensure_ascii=False) for value in values)
        return (
            f"To list them, make the same call again with this condition added: {column} equals, once for each of: "
            f"{named}, side by side."
        )

    @staticmethod
    def _counted(totals: list[str]) -> str:
        if not totals:
            return "no line above counts them, since the groups are the currencies or units themselves."
        return "the lines for all rows count them too." if len(totals) > 1 else "the line for all rows counts them too."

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
        number condition has no spelling to correct."""
        texts = [condition for condition in where if condition.operator not in _NUMBER_OPERATORS]
        if not texts or not rows:
            return []
        index = TableAggregation.column_index(columns, texts[0].column)
        values = list(dict.fromkeys(row[index].strip() for row in rows if row[index].strip()))
        return [f"No row meets the conditions. Values in {columns[index]}: {'; '.join(values[:VALUES_SHOWN])}"]

    @staticmethod
    def _line(cells: list[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"
