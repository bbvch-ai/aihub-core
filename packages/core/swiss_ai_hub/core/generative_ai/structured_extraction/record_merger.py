from collections import Counter

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema
from swiss_ai_hub.core.generative_ai.structured_extraction.record_text import RecordText
from swiss_ai_hub.core.generative_ai.structured_extraction.text_window import TextWindow

Record = dict[str, RecordValue]


class RecordMerger:
    """Joins per-window records into one list, dropping the records read twice.

    Equal values alone never make a copy: many rows of a table are equal when only two of its columns are asked for. A
    record is one of the window before only when

    - it was read from the text both windows hold, at most as often as that text states it, or
    - it is the first one not read from there and continues a record before: an invoice whose lines fill several
      windows, or a paragraph cut at the boundary. A table row continues nothing.

    Even then it must be *compatible* with the record it repeats: no known value contradicts. A window that cuts off
    the invoice header has the header fields null, and the kept record takes the other's non-null values. Values may be
    worded differently, such as an address with and without the contact person.
    """

    @staticmethod
    def merge(windows: list[list[Record]], texts: list[TextWindow], positions: list[int] | None = None) -> list[Record]:
        """`texts` are the windows the records were read from. `positions` are their places in the document when only
        some were read: windows that are not neighbours there share no text, so their records are never taken for
        copies of each other."""
        positions = positions if positions is not None else list(range(len(windows)))
        merged: list[Record] = []
        previous: list[int] = []
        last: int | None = None
        for index, (window, text) in enumerate(zip(windows, texts, strict=True)):
            if index > 0 and positions[index] != positions[index - 1] + 1:
                previous, last = [], None
            previous = RecordMerger._add(window, text, merged, previous, last)
            last = previous[-1] if previous else last
        return merged

    @staticmethod
    def _add(
        window: list[Record], text: TextWindow, merged: list[Record], previous: list[int], last: int | None
    ) -> list[int]:
        """Adds one window's records and returns where each of them is in `merged`."""
        excerpt, repeated = RecordText(text.text), RecordText(text.repeated)
        unclaimed, claims = list(previous), Counter[tuple[RecordValue, ...]]()
        places: list[int] = []
        for record in window:
            values = RecordMerger._values(record)
            match = None
            if claims[values] < RecordMerger._times_repeated(values, excerpt, repeated):
                match = RecordMerger._first_compatible(record, unclaimed, merged)
            if match is not None:
                claims[values] += 1
                unclaimed.remove(match)
                last = None if match == last else last
            elif last is not None:
                if not RecordMerger._is_new_row(values, excerpt, alone=len(window) == 1):
                    match = RecordMerger._continued(record, excerpt, last, unclaimed, merged)
                last = None
            if match is None:
                merged.append(dict(record))
                places.append(len(merged) - 1)
            else:
                RecordMerger._fill_gaps(merged[match], record)
                places.append(match)
        return places

    @staticmethod
    def _continued(
        record: Record, excerpt: RecordText, last: int, unclaimed: list[int], merged: list[Record]
    ) -> int | None:
        """The record before that this one continues: the last one, or, when the model took values from the document's
        opening, any of the window before, since the opening belongs to the document's first record."""
        from_opening = any(not excerpt.times(value) for value in RecordMerger._values(record))
        return RecordMerger._first_compatible(record, [last, *unclaimed] if from_opening else [last], merged)

    @staticmethod
    def _content(record: Record) -> Record:
        """The match mark is the model's judgement, not the record's content."""
        return {name: value for name, value in record.items() if name != RecordSchema.MATCH_FIELD}

    @staticmethod
    def _values(record: Record) -> tuple[RecordValue, ...]:
        return tuple(value for value in RecordMerger._content(record).values() if value is not None)

    @staticmethod
    def _is_new_row(values: tuple[RecordValue, ...], excerpt: RecordText, alone: bool) -> bool:
        """Whether the record is a table row of this excerpt. Values the excerpt does not state are header values from
        the document's opening. A record with such values that is `alone` in its window may as well be the invoice
        itself, of which the excerpt states only the total, in a table row of its own."""
        stated = [value for value in values if excerpt.times(value)]
        return excerpt.has_row_with(stated) and (len(stated) == len(values) or not alone)

    @staticmethod
    def _times_repeated(values: tuple[RecordValue, ...], excerpt: RecordText, repeated: RecordText) -> int:
        """How many records with these values the repeated text can hold. A value the excerpt does not state came from
        the document's opening and says nothing about where the record stands. A record that stands on one line is
        counted by its lines: values of different lines, each repeated, are no repeated record."""
        stated = [value for value in values if excerpt.times(value)]
        if excerpt.lines_with(stated):
            return repeated.lines_with(stated)
        return min((repeated.times(value) for value in stated), default=0)

    @staticmethod
    def _first_compatible(record: Record, candidates: list[int], merged: list[Record]) -> int | None:
        """An equal record before one that is only worded alike, which may be another line of the document."""
        compatible = [index for index in candidates if RecordMerger._compatible(record, merged[index])]
        content = RecordMerger._content(record)
        equal = (index for index in compatible if RecordMerger._content(merged[index]) == content)
        return next(equal, next(iter(compatible), None))

    @staticmethod
    def _compatible(first: Record, second: Record) -> bool:
        content = RecordMerger._content(first)
        shared = [name for name, value in content.items() if value is not None and second.get(name) is not None]
        return bool(shared) and all(RecordMerger._same(first[name], second[name]) for name in shared)

    @staticmethod
    def _same(first: RecordValue, second: RecordValue) -> bool:
        """One wording may say more than the other, but not another number: `CHF 10` is not `CHF 10.50`."""
        if first == second or not (isinstance(first, str) and isinstance(second, str)):
            return first == second
        words, others = RecordText.words(first), RecordText.words(second)
        other_number = any(character.isdigit() for word in words ^ others for character in word)
        return bool(words and others) and not other_number and (words <= others or others <= words)

    @staticmethod
    def _fill_gaps(kept: Record, duplicate: Record) -> None:
        for name, value in duplicate.items():
            if kept.get(name) is None:
                kept[name] = value
        if kept.get(RecordSchema.MATCH_FIELD) == RecordSchema.MATCH_UNSURE and duplicate.get(RecordSchema.MATCH_FIELD):
            kept[RecordSchema.MATCH_FIELD] = duplicate[RecordSchema.MATCH_FIELD]
