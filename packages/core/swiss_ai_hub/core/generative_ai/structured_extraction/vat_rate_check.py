import bisect
import csv
import logging
import re
from collections.abc import Iterator
from typing import Annotated

from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema

logger = logging.getLogger(__name__)

# Lookarounds rather than \b, so the column names of an export (`vat_rate`) match while "Steuerberatung" does not.
_VAT = (
    r"(?<![^\W_])(?:mwst|mwst\.?-?satz|[^\W\d_]{0,40}steuer|ust|vat|gst|tax|tva|taxe|iva|imposta)"
    r"(?:satz|satzes|betrag)?(?![^\W_])"
)
_DISCOUNT = (
    r"(?<![^\W_])(?:[^\W\d_]{0,40}rabatt|skonto|nachlass|discount|rebate|remise|rabais|escompte|sconto)(?![^\W_])"
)
_LABEL = re.compile(rf"(?P<vat>{_VAT})|(?P<discount>{_DISCOUNT})", re.IGNORECASE)
_RATE_WORD = re.compile(r"(?<![^\W_])(?:satz|ansatz|rate|taux|aliquota)(?![^\W_])", re.IGNORECASE)
_NUMBER = re.compile(r"(?<![\d.,'’])\d+(?:[.,]\d+)?(?![\d'’]|[.,]\d)")
_PERCENTAGE = re.compile(_NUMBER.pattern + r"(?=\s*(?:%|prozent|percent|pour cent|per cento))", re.IGNORECASE)
_ONLY_PUNCTUATION = re.compile(r"[^\w,;|]*")
# The schema prompt asks for English names, but a model may keep the word of the request.
_TAX_NAME = re.compile(r"(?:^|_)(?:vat|gst|tax|mwst|ust|mehrwertsteuer|tva|iva)(?:_|$)")
_RATE_NAME = re.compile(r"(?:^|_)(?:rate|percent|percentage|pct|satz|taux|aliquota)(?:_|$)")
_DELIMITERS = (";", "\t", ",")
_MIN_DELIMITED_COLUMNS = 3


class VatRateCheck:
    """Empties a VAT rate the document does not label as one.

    Models put the discount of an invoice line into the VAT column when the document states no VAT beside it, and no
    prompt wording stops them reliably. A made-up tax rate reads as a fact in the table, an empty cell does not, so
    whether a percentage is a tax is decided by the text around it. The whole document counts, not one window: the rate
    of a line often stands only in the totals or in a note.

    The column is recognised by its name. A flag the schema model sets on each field would be more direct, but one more
    property there makes gemma-4-31B-it stall under strict structured output.
    """

    @staticmethod
    def apply(
        schema: RecordSchema, records: Annotated[list[dict[str, RecordValue]], "Changed copies are returned"], text: str
    ) -> list[dict[str, RecordValue]]:
        names = [field.name for field in schema.fields if VatRateCheck.is_vat_rate(field)]
        if not names or not records:
            return records
        labelled = VatRateCheck._labelled_numbers(text)
        return [VatRateCheck._checked(record, names, labelled) for record in records]

    @staticmethod
    def is_vat_rate(field: RecordField) -> bool:
        return bool(_TAX_NAME.search(field.name) and _RATE_NAME.search(field.name))

    @staticmethod
    def _checked(record: dict[str, RecordValue], names: list[str], labelled: set[float]) -> dict[str, RecordValue]:
        unlabelled = {name: None for name in names if not VatRateCheck._is_labelled(record.get(name), labelled)}
        if unlabelled:
            logger.info("[extract] emptied %s: the document labels no such VAT rate", ", ".join(unlabelled))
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
        labelled: set[float] = set()
        for heading, rows in VatRateCheck._blocks(text):
            if rows:
                labelled |= VatRateCheck._labelled_in_table(heading, rows)
            else:
                labelled |= VatRateCheck._labelled_in_line(heading)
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
                yield (f"{above} {stripped}" if not re.search(r"[^\W\d_]", stripped) else stripped), []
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
    def _labelled_in_table(heading: str, rows: list[list[str]]) -> set[float]:
        labelled: set[float] = set()
        about_vat = VatRateCheck._names_vat(" ".join([heading, *rows[0]]))
        vat_columns: set[int] = set()
        discount_columns: set[int] = set()
        for row in rows:
            beside = ""
            for column, cell in enumerate(row):
                labelled |= VatRateCheck._labelled_in_line(cell)
                if not re.search(r"\d", cell):
                    if VatRateCheck._names_vat(cell) or (about_vat and _RATE_WORD.search(cell)):
                        vat_columns.add(column)
                    if VatRateCheck._names_discount(cell):
                        discount_columns.add(column)
                elif column in vat_columns or (column not in discount_columns and VatRateCheck._names_vat(beside)):
                    labelled.update(VatRateCheck._numbers(cell))
                beside = cell or beside
        return labelled

    @staticmethod
    def _labelled_in_line(line: str) -> set[float]:
        """The percentages whose closest label is a tax: "less 13 % discount, plus 8.1 % VAT" labels only 8.1."""
        labels = list(_LABEL.finditer(line))
        if not any(label["vat"] for label in labels):
            return set()
        numbers = list(_PERCENTAGE.finditer(line)) or list(_NUMBER.finditer(line))
        return {
            VatRateCheck._as_float(number.group())
            for number in numbers
            if VatRateCheck._closest_label(line, number, labels)["vat"]
        }

    @staticmethod
    def _closest_label(line: str, number: re.Match[str], labels: list[re.Match[str]]) -> re.Match[str]:
        following = bisect.bisect_left(labels, number.end(), key=lambda label: label.start())
        before = labels[following - 1] if following else None
        after = labels[following] if following < len(labels) else None
        if before and _ONLY_PUNCTUATION.fullmatch(line, before.end(), number.start()):
            return before
        if after and _ONLY_PUNCTUATION.fullmatch(line, number.end(), after.start()):
            return after
        return before or labels[0]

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
