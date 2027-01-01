import bisect
import csv
import re
from collections.abc import Iterator
from typing import Annotated, Self

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema

# Lookarounds rather than \b, so the column names of an export (`vat_rate`) match while "Steuerberatung" does not. A
# digit may follow directly, because OCR drops spaces ("MWST8.1%").
_VAT = (
    r"(?<![^\W_])(?:m\.?w\.?[-\s]?st|mwst\.?-?satz|[^\W\d_]{0,40}steuern?|u\.?st|v\.?a\.?t|gst|tax(?:es?)?|t\.?v\.?a|i\.?v\.?a"
    r"|imposta)(?:satz|satzes|betrag)?(?![^\W\d_])"
)
_DISCOUNT = (
    r"(?<![^\W_])(?:[^\W\d_]{0,40}rabatte?n?|rab|skont[oi]|nachlass|nachlässe|abzug|[^\W\d_]{0,40}reduktion|discounts?"
    r"|rebates?|reduction|off|remises?|rabais|réductions?|escomptes?|scont[oi]|riduzion[ei])(?![^\W\d_])"
)
_LABEL = re.compile(rf"(?P<vat>{_VAT})|(?P<discount>{_DISCOUNT})", re.IGNORECASE)
_RATE_WORD = re.compile(r"(?<![^\W_])(?:satz|ansatz|rate|taux|aliquota)(?![^\W_])", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d'’])(?<!\d[.,])\d+(?:[.,]\d+)?(?![\d'’]|[.,]\d)")
_PERCENTAGE = re.compile(_NUMBER.pattern + r"(?=\s*(?:%|prozent|percent|pour cent|per cento))", re.IGNORECASE)
_ONLY_PUNCTUATION = re.compile(r"[^\w,;|]*")
_SEPARATED = re.compile(r"[\d,;|]")
# Four letters before the full stop, so an abbreviation ("gesetzl. MWST") does not end a sentence.
_SENTENCE_END = re.compile(r"[^\W\d_]{4}[.!?]\s+(?=[^\W\d_])")
# "Hosting excl. VAT" and "Price incl. VAT" say how a price is meant, not that the number below or beside is a tax.
# "plus VAT" does so only after other text: alone in its cell it labels the tax itself.
_PRICE_NOTE = re.compile(
    r"(?<![^\W_])(?:exkl|excl|exklusive|excluding|exclusive|excluded|ohne|without|hors|exclue?s?|esclus[aoe]|senza"
    r"|inkl|incl|inklusive|including|inclusive|included|mit|with|avec|incluse?s?|comprise?s?|inclus[aoi]|compres[aoei]|con"
    r"|vor|before|avant|prima|(?<=\w[\s_])(?:zzgl|zuzüglich|plus))(?![^\W_])",
    re.IGNORECASE,
)
# The note of a tax label: "exkl." in "Preise exkl. gesetzl. MWST", also behind it in "MWST exkl.". Not across a number,
# so "exkl. 8.1 % MWST" still states the rate.
_MAX_NOTE_GAP = 30
_NOTE_BEFORE = re.compile(rf"(?:{_PRICE_NOTE.pattern})[^\d,;|]{{0,{_MAX_NOTE_GAP}}}\Z", re.IGNORECASE)
# Only words that can end a note. A preposition behind the tax opens something else: "MWST ohne Rabatt 8.1 %".
_NOTE_BEHIND = re.compile(
    r"\s*(?:non\s+)?(?:exkl|excl|exklusive|excluded|exclue?s?|esclus[aoe]|inkl|incl|inklusive|included|incluse?s?"
    r"|comprise?s?|inclus[aoi]|compres[aoei])(?![^\W_])",
    re.IGNORECASE,
)
# The words in between and the longest word of a note.
_MAX_NOTE_DISTANCE = _MAX_NOTE_GAP + 20
# "13 % Partnerkondition" says what the percentage is for, "2.6 % CHF 1.30" and "2.6 % auf 50.00" do not.
_NAMED_AFTER = re.compile(
    r"\s*+(?:%|prozent|percent|pour cent|per cento)?+[^\d,;|.]{0,30}?(?<![^\W\d_])[^\W\d_]{4}", re.IGNORECASE
)
_INCLUDED_TAX = re.compile(rf"\W*(?:inkl|incl|inklusive|including)\W*{_VAT}\W*", re.IGNORECASE)
_NAMES_RATE = re.compile(r"%|satz|rate|taux|aliquota|percent|prozent|pct", re.IGNORECASE)
_NUMBER_OF_A_RATE = re.compile(rf"(?:satz|rate|taux|aliquota)[\s:=|]*({_NUMBER.pattern})", re.IGNORECASE)
_FRACTION = re.compile(r"0[.,]\d+")
# An amount has two decimals, so "0.081" is a rate even under a heading that could also stand for the amount.
_FRACTION_OF_A_RATE = re.compile(r"0[.,]\d{3,}")
_LETTER = re.compile(r"[^\W\d_]")
_DIGIT = re.compile(r"\d")
# The schema prompt asks for English names, but a model may keep the word of the request.
_TAX_NAME = re.compile(r"(?:^|_)(?:vat|gst|tax|mwst|ust|mehrwertsteuer|tva|iva)(?:_|$)")
_RATE_NAME = re.compile(r"(?:^|_)(?:rate|percent|percentage|pct|satz|taux|aliquota)(?:_|$)")
_COMPOUND_NAME = re.compile(r"(?:^|_)(?:vat|gst|tax|mwst|ust|mehrwertsteuer|steuer)(?:rate|satz)(?:_|$)")
_DELIMITERS = (";", "\t", ",")
_MIN_DELIMITED_COLUMNS = 3
_MAX_LABEL_DISTANCE = 200


class VatRateCheck:
    """Empties a VAT rate the document does not label as one.

    Models put the discount of an invoice line into the VAT column when the document states no VAT beside it, and no
    prompt wording stops them reliably. A made-up tax rate reads as a fact in the table, an empty cell does not, so
    whether a percentage is a tax is decided by the text around it. The whole document counts, not one window: the rate
    of a line often stands only in the totals or in a note.

    The column is recognised by its name. A flag the schema model sets on each field would be more direct, but one more
    property there makes gemma-4-31B-it stall under strict structured output.
    """

    def __init__(
        self,
        names: Annotated[list[str], "Fields that hold a VAT rate"],
        labelled: Annotated[set[float], "Numbers the document labels as a tax rate"],
    ) -> None:
        self.names = names
        self.labelled = labelled
        self.emptied = 0

    @classmethod
    def for_document(cls, schema: RecordSchema, text: Annotated[str, "The whole document"]) -> Self:
        names = [field.name for field in schema.fields if cls.is_vat_rate(field)]
        return cls(names, cls._labelled_numbers(text) if names else set())

    def checked(self, records: list[dict[str, RecordValue]]) -> list[dict[str, RecordValue]]:
        """Copies of the records without the rates the document does not label.

        Every answer is checked before records of overlapping windows are merged: a discount read as the rate in one
        window contradicts the correct rate in the next, and the merger would keep the line twice.
        """
        return [self._without_unlabelled(record) for record in records]

    @staticmethod
    def is_vat_rate(field: RecordField) -> bool:
        return bool(
            (_TAX_NAME.search(field.name) and _RATE_NAME.search(field.name)) or _COMPOUND_NAME.search(field.name)
        )

    def _without_unlabelled(self, record: dict[str, RecordValue]) -> dict[str, RecordValue]:
        unlabelled = {name: None for name in self.names if not self._is_labelled(record.get(name), self.labelled)}
        self.emptied += len(unlabelled)
        return record | unlabelled

    @staticmethod
    def _is_labelled(value: RecordValue, labelled: set[float]) -> bool:
        """A rate may come back as a fraction (0.081) of the printed percentage (8.1). Zero stands for "exempt", which
        documents state in words."""
        numbers = VatRateCheck._numbers(value) if isinstance(value, str) else [value]
        rates = [float(number) for number in numbers if number]
        return all(round(rate, 4) in labelled or round(rate * 100, 4) in labelled for rate in rates)

    @staticmethod
    def _labelled_numbers(text: str) -> set[float]:
        """A percentage beside a note on prices ("13 % exkl. MWST") can be the tax or a discount, so it counts only when
        the document states no rate clearly."""
        clear = VatRateCheck._labelled_anywhere(text, by_notes=False)
        # Not every clear number is a rate: "MWST 8.10" is an amount and must not rule out the rate beside a note.
        states_a_rate = clear & VatRateCheck._written_as_rates(text)
        return clear if states_a_rate else VatRateCheck._labelled_anywhere(text, by_notes=True)

    @staticmethod
    def _written_as_rates(text: str) -> set[float]:
        """Numbers with a percent sign, behind a word such as "Satz" or below a heading that names a tax rate."""
        rates = {VatRateCheck._as_float(number.group()) for number in _PERCENTAGE.finditer(text)}
        rates |= {VatRateCheck._as_float(number.group(1)) for number in _NUMBER_OF_A_RATE.finditer(text)}
        for heading, rows in VatRateCheck._blocks(text):
            about_vat = bool(rows) and VatRateCheck._names_vat(" ".join([heading, *rows[0]]))
            columns: dict[int, str] = {}
            for index, row in enumerate(rows):
                if VatRateCheck._is_heading(index, row):
                    columns |= {
                        column: cell
                        for column, cell in enumerate(row)
                        if _NAMES_RATE.search(cell) and VatRateCheck._heads_a_rate(cell, about_vat)
                    }
                for column, label in columns.items():
                    if column < len(row):
                        rates |= VatRateCheck._rates(row[column], label)
        return rates

    @staticmethod
    def _labelled_anywhere(
        text: str, by_notes: Annotated[bool, "Whether a note on prices labels a percentage beside it"]
    ) -> set[float]:
        labelled: set[float] = set()
        for heading, rows in VatRateCheck._blocks(text):
            if rows:
                labelled |= VatRateCheck._labelled_in_table(heading, rows, by_notes)
            else:
                labelled |= VatRateCheck._labelled_in_line(heading, by_notes)
        return labelled | VatRateCheck._labelled_with_decimal_comma(text, by_notes)

    @staticmethod
    def _labelled_with_decimal_comma(text: str, by_notes: bool) -> set[float]:
        """Read from the whole line, because "MWST 8,1 % 8,10" looks like three comma-separated values. Only numbers
        written with a comma count, so the values of a real comma-separated row stay in their columns."""
        labelled: set[float] = set()
        for line in text.splitlines():
            if "," in line and not line.lstrip().removeprefix("<table>").startswith("|"):
                numbers = VatRateCheck._labelled_matches(line, by_notes)
                labelled.update(VatRateCheck._as_float(number) for number in numbers if "," in number)
        return labelled

    @staticmethod
    def _blocks(text: str) -> Iterator[tuple[str, list[list[str]]]]:
        """Every line outside a table with no rows, and every table with the line above it."""
        above, rows, delimiter = "", [], None
        for line in text.splitlines():
            stripped = line.strip().removeprefix("<table>").removesuffix("</table>").strip()
            cells, delimiter = VatRateCheck._cells(stripped, delimiter, len(rows[0]) if rows else 0)
            if cells:
                rows.append(cells)
                continue
            if rows:
                yield above, rows
                above, rows = "", []
            if stripped:
                # A label alone on its line belongs to the value on the next one.
                yield (f"{above} {stripped}" if not _LETTER.search(stripped) else stripped), []
                above = stripped
        if rows:
            yield above, rows

    @staticmethod
    def _cells(line: str, delimiter: str | None, columns: int) -> tuple[list[str], str | None]:
        """The cells of a markdown row, or of a line with as many delimited values as the lines above it."""
        if line.startswith("|"):
            return [cell.strip() for cell in line.strip("|").split("|")], None
        for candidate in [delimiter] if delimiter else _DELIMITERS:
            if candidate not in line or len(line) > csv.field_size_limit():
                continue
            cells = [cell.strip() for cell in next(csv.reader([line], delimiter=candidate))]
            if len(cells) == columns or (not columns and len(cells) >= _MIN_DELIMITED_COLUMNS):
                return cells, candidate
        return [], None

    @staticmethod
    def _labelled_in_table(heading: str, rows: list[list[str]], by_notes: bool) -> set[float]:
        labelled: set[float] = set()
        about_vat = VatRateCheck._names_vat(" ".join([heading, *rows[0]]))
        vat_columns: dict[int, str] = {}
        discount_columns: set[int] = set()
        for index, row in enumerate(rows):
            is_heading = VatRateCheck._is_heading(index, row)
            beside = ""
            for column, cell in enumerate(row):
                labelled |= VatRateCheck._labelled_in_line(cell, by_notes)
                if not _DIGIT.search(cell):
                    if is_heading and VatRateCheck._heads_a_rate(cell, about_vat):
                        vat_columns[column] = cell
                    if VatRateCheck._names_discount(cell):
                        discount_columns.add(column)
                elif column in vat_columns:
                    labelled |= VatRateCheck._rates(cell, vat_columns[column])
                elif column not in discount_columns and VatRateCheck._labels_next_cell(beside, cell):
                    labelled |= VatRateCheck._rates(cell, beside)
                beside = cell or beside
        return labelled

    @staticmethod
    def _is_heading(index: int, row: list[str]) -> bool:
        """ "MWST" beside an amount in a later row is a line of the totals, not the heading of the positions below."""
        return index == 0 or not any(_DIGIT.search(cell) for cell in row)

    @staticmethod
    def _heads_a_rate(cell: str, about_vat: bool) -> bool:
        return VatRateCheck._labels_a_tax(cell) or bool(
            about_vat and _RATE_WORD.search(cell) and not _PRICE_NOTE.search(cell)
        )

    @staticmethod
    def _labelled_in_line(line: str, by_notes: bool) -> set[float]:
        return {VatRateCheck._as_float(number) for number in VatRateCheck._labelled_matches(line, by_notes)}

    @staticmethod
    def _labelled_matches(line: str, by_notes: bool) -> list[str]:
        """The percentages whose closest label is a tax: "less 13 % discount, plus 8.1 % VAT" labels only 8.1."""
        labels = list(_LABEL.finditer(line))
        if not any(label["vat"] for label in labels):
            return []
        numbers = list(_PERCENTAGE.finditer(line))
        if not numbers and (_NAMES_RATE.search(line) or not _PRICE_NOTE.search(line)):
            numbers = list(_NUMBER.finditer(line))
        closest = ((number, VatRateCheck._closest_label(line, number, labels)) for number in numbers)
        return [
            number.group()
            for number, label in closest
            if label and label["vat"] and VatRateCheck._states_the_rate(line, number, label, labels, by_notes)
        ]

    @staticmethod
    def _states_the_rate(
        line: str, number: re.Match[str], label: re.Match[str], labels: list[re.Match[str]], by_notes: bool
    ) -> bool:
        """Whether the label names this number as a tax. A note on prices does so only right beside it: "inkl. MWST
        8.1 %", but not "Reseller 13 %, Preise exkl. MWST" or "exkl. MWST. 13 % Rabatt". A full stop may end the
        sentence or belong to "MwSt.", so behind one the number must not go on to name something else."""
        note = _NOTE_BEFORE.search(line, max(0, label.start() - _MAX_NOTE_DISTANCE), label.start())
        if not note and not _NOTE_BEHIND.match(line, label.end()):
            return True
        if number.end() <= label.start():
            start = note.start() if note else label.start()
            return by_notes and bool(_ONLY_PUNCTUATION.fullmatch(line, number.end(), start))
        if VatRateCheck._starts_a_discount(line, number, labels):
            return False
        gap = line[label.end() : number.start()]
        if by_notes or _RATE_WORD.search(gap):
            return True
        opens_a_sentence = "." in gap and _NAMED_AFTER.match(line, number.end())
        return bool(_ONLY_PUNCTUATION.fullmatch(gap)) and not opens_a_sentence

    @staticmethod
    def _starts_a_discount(line: str, number: re.Match[str], labels: list[re.Match[str]]) -> bool:
        """ "13 % Rabatt", but not "8.1 % Rabatt 5 %", where the discount has a number of its own."""
        discount = VatRateCheck._labels_around(number, labels)[1]
        if not discount or not discount["discount"]:
            return False
        own_number = _NUMBER.search(line, discount.end(), discount.end() + _MAX_LABEL_DISTANCE)
        return not _SEPARATED.search(line, number.end(), discount.start()) and not (
            own_number and _ONLY_PUNCTUATION.fullmatch(line, discount.end(), own_number.start())
        )

    @staticmethod
    def _closest_label(line: str, number: re.Match[str], labels: list[re.Match[str]]) -> re.Match[str] | None:
        """A label right beside the number, else one in the same part of the sentence, else the one before it. None
        when the sentence of the number has no label nearby."""
        before, after = VatRateCheck._labels_around(number, labels)
        sides = [
            (label, line[start:end])
            for label, start, end in (
                (before, before.end() if before else 0, number.start()),
                (after, number.end(), after.start() if after else 0),
            )
            if label and end - start <= _MAX_LABEL_DISTANCE and not _SENTENCE_END.search(line, start, end)
        ]
        for is_close in (_ONLY_PUNCTUATION.fullmatch, lambda gap: not _SEPARATED.search(gap)):
            for label, gap in sides:
                if is_close(gap):
                    return label
        return sides[0][0] if sides else None

    @staticmethod
    def _labels_around(
        number: re.Match[str], labels: list[re.Match[str]]
    ) -> tuple[re.Match[str] | None, re.Match[str] | None]:
        following = bisect.bisect_left(labels, number.end(), key=lambda label: label.start())
        return labels[following - 1] if following else None, labels[following] if following < len(labels) else None

    @staticmethod
    def _rates(cell: str, label: str) -> set[float]:
        """Excel stores 8.1 % as 0.081, so a fraction counts as the percentage it stands for too. Not "0.13" below a
        plain "VAT", which is more likely an amount and would let a discount of 13 % pass."""
        numbers = set(VatRateCheck._numbers(cell))
        fraction = _FRACTION if _NAMES_RATE.search(label) else _FRACTION_OF_A_RATE
        if fraction.fullmatch(cell):
            numbers |= {round(number * 100, 4) for number in numbers}
        return numbers

    @staticmethod
    def _labels_a_tax(cell: str) -> bool:
        return VatRateCheck._names_vat(cell) and not _PRICE_NOTE.search(cell)

    @staticmethod
    def _labels_next_cell(cell: str, following: str) -> bool:
        """ "incl. VAT" alone beside a percentage is a line of the totals, not a note on a price."""
        return VatRateCheck._labels_a_tax(cell) or bool(_INCLUDED_TAX.fullmatch(cell) and _PERCENTAGE.search(following))

    @staticmethod
    def _names_vat(text: str) -> bool:
        return any(label["vat"] for label in _LABEL.finditer(text))

    @staticmethod
    def _names_discount(text: str) -> bool:
        return any(label["discount"] for label in _LABEL.finditer(text))

    @staticmethod
    def _numbers(text: str) -> list[float]:
        return [VatRateCheck._as_float(number.group()) for number in _NUMBER.finditer(text)]

    @staticmethod
    def _as_float(number: str) -> float:
        return round(float(number.replace(",", ".")), 4)
