import re
from typing import Annotated, Self

from swiss_ai_hub.core.generative_ai.structured_extraction.dollar_meaning import DollarMeaning
from swiss_ai_hub.core.generative_ai.structured_extraction.extracted_record import RecordValue
from swiss_ai_hub.core.generative_ai.structured_extraction.record_field import RecordField
from swiss_ai_hub.core.generative_ai.structured_extraction.record_schema import RecordSchema

CANADIAN_DOLLAR = "CAD"
US_DOLLAR = "USD"
UNKNOWN_DOLLAR = "$"

_CURRENCY_NAME = re.compile(r"currenc|wahrung|waehrung|devise|monnaie|valuta|divisa|(?:^|_)ccy(?:_|$)")
_BARE_DOLLAR = re.compile(r"\$|dollars?", re.IGNORECASE)
_US_DOLLAR = re.compile(
    "|".join([r"usd(?:\s?\$)?", r"\$\s?usd?", r"u\.?s\.?\s?\$", r"(?:u\.?s\.?|american)[\s-]?dollars?"]), re.IGNORECASE
)

_TAG = re.compile(r"<[^<>]{1,200}>")
_PRINTS_DOLLAR = re.compile(r"\$|(?<![^\W_])dollars?(?![^\W_])", re.IGNORECASE)
_PRINTS_US_DOLLAR = re.compile(
    "|".join(
        [
            # Not as a rate of exchange: "1 USD = 1.36 CAD", "USD/CHF", "CHF/USD".
            r"(?<![^\W\d_])(?<![A-Z]{3}/)(?i:usd)(?![^\W\d_]|\s*=\s*\d|/[A-Z]{3})",
            # "US $" only in capitals: "shall pay us $500".
            r"(?<![^\W\d_])(?:us\$|U\.?S\.?[\s-]?\\?\$)",
            r"\$\s?(?:\d[\d,.' ]{0,15}\s?)?US(?![^\W\d_])",
            r"(?<![^\W\d_])(?:US|U\.S\.)\s(?i:funds|currency)",
            r"(?<![^\W\d_])(?i:(?:u\.?s\.?a?\.?|united states|american|amerikanische[nr]?)[\s-]?dollar)",
            r"(?<![^\W\d_])(?i:dollar[a-z]{0,2}\s"
            r"(?:us|usa|des [eé]tats-unis|am[eé]ricains?|americani?|statunitens[ei]))(?![^\W\d_])",
        ]
    )
)

# A rate or an amount right after its label.
_CHARGED = (
    r"(?![^\W\d_])[^\w\n]{0,20}"
    # A short word: "HST incl. 1.30", "TPS/GST RM | $14.76".
    r"(?:[A-Za-z]{1,4}[^\w\n]{1,20})?"
    # A registration number, which alone is no charge: a vendor abroad prints "GST/HST No. 123456789 RT0001".
    r"(?:\d{6,10}\s?(?:RT|TQ)\s?\d{4}[^\w\n]{0,20})?\n?[^\w\n]{0,20}"
    # Not zero: "GST/HST 0.00" stands on invoices in US dollars.
    r"(?![0.,]+(?!\d))"
    r"(?:\d{1,2}(?:[.,]\d{1,4})?\s?%|\d[\d,.' ]{0,15}[.,]\d{2}(?!\d))"
)
_CANADIAN_TAX = re.compile(rf"(?<![^\W_])(?:H\.?S\.?T|T\.?V\.?Q|T\.?P\.?S\.?\s?/\s?G\.?S\.?T){_CHARGED}")
# HST is also Hawaii's time zone.
_TIME_OF_DAY = re.compile(r"\d:\d{2}(?:\s?[AP]\.?M\.?)?[\s(]*$", re.IGNORECASE)
_TIME_CHARACTERS = 12
# Australia, Singapore and India charge GST too, at other rates, so it is Canadian only at 5 %, and beside a Canadian
# address or a provincial tax. QST is left out: it is also the Swiss withholding tax.
_SHARED_TAX = re.compile(r"(?<![^\W_])(?:G\.?S\.?T|T\.?P\.?S)\.?[^\w\n]{0,10}5(?:[.,]0+)?\s?%")
_PROVINCIAL_TAX = re.compile(rf"(?<![^\W_])P\.?S\.?T{_CHARGED}")
_CANADIAN_ADDRESS = re.compile(
    r",\s*(?:ON|QC|PQ|BC|AB|MB|SK|NS|NB|NT|NU|YT)(?![^\W_])|(?<![^\W_])[ABCEGHJ-NPRSTVXY]\d[A-Z][\s-]\d[A-Z]\d(?![^\W_])"
    r"|(?<![^\W_])(?:Canada|CANADA)[ \t]*(?:$|\|)",
    re.MULTILINE,
)
_TAX_UNKNOWN_IN_THE_US = re.compile(rf"(?<![^\W_])G\.?S\.?T{_CHARGED}")

# States by how their ZIP codes start, which tells "Boise ID 83702" from "Terminal ID 84829" and "DE 10115 Berlin".
_STATES_BY_ZIP = {
    "0": "CT|MA|ME|NH|NJ|PR|RI|VT",
    "1": "NY|PA",
    "19": "DE",
    "2": r"D\.?C\.?|MD|NC|SC|VA|WV",
    "3": "AL|FL|GA|MS|TN",
    "4": "IN|KY|MI|OH",
    "5": "IA|MN|MT|ND|SD|WI",
    "6": "IL|KS|MO|NE",
    "7": "AR|LA|OK|TX",
    "8": "AZ|CO|NM|NV|UT|WY",
    "83": "ID",
    "9": "AK|CA|HI|OR|WA",
}
_ZIP_CODES = "|".join(rf"(?:{states})[\s,|]+{start}\d{{{5 - len(start)}}}" for start, states in _STATES_BY_ZIP.items())
_US_ZIP_CODE = re.compile(
    rf"(?<=[^\W\d_][\s,])\s*(?:{_ZIP_CODES})(?!\d)"
    r"|(?<!\d)\d{5}(?:-\d{4})?[\s,|]{1,5}(?:USA|U\.S\.A|United States)"
)
# Only the states that are no word, country, title or Swiss canton as well ("SOUP, OR SALAD", "Berlin, DE", "Lee, MD").
_US_STATE = re.compile(
    r"(?<=[^\W\d_]{3})(?<!Ontario)"
    r"(?<!Qu[eé]bec)(?<!Toronto)(?<!Montr[eé]al)(?<!Vancouver)(?<!Calgary)(?<!Ottawa)"
    r",[ \t]*(?:AK|AZ|CA|CT|FL|GA|IA|IL|KS|KY|MA|MI|MN|MO|NC|NH|NJ|NM|NV|NY|OH|PA|RI|SC|TN|TX|UT|VA|VT"
    r"|WA|WI|WV|WY)(?![^\W_]|[\s,]+\d{4}(?!\d))"
)


class DollarCurrencyCheck:
    """Checks an answer of USD or `$` against what the document shows, and writes `$` where that does not support USD.

    More than twenty currencies are written `$`. Asked for a currency code, models answer USD for most of them, also
    for a receipt that charges Canadian taxes, and differently from run to run. A guessed USD reads as a fact and is
    added to real US dollars, a `$` does not. A code is therefore written only where nothing in the document speaks
    against it, and any other code the model gave is kept: it chose that one against its habit.
    """

    def __init__(
        self,
        names: Annotated[list[str], "Fields that hold a currency"],
        meaning: Annotated[DollarMeaning, "What USD and `$` stand for in this document"],
    ) -> None:
        self.names = names
        self.meaning = meaning
        self.changed = 0

    @classmethod
    def for_document(
        cls,
        schema: RecordSchema,
        text: Annotated[str, "The whole document, since its address or taxes often stand far from the amount"],
        title: Annotated[str, "Shown to the model as well, so a currency named there is no guess"] = "",
    ) -> Self:
        names = [field.name for field in schema.fields if cls.is_currency(field)]
        return cls(names, cls._meaning(_TAG.sub(" | ", f"{title}\n{text}")) if names else DollarMeaning())

    def checked(self, records: list[dict[str, RecordValue]]) -> list[dict[str, RecordValue]]:
        """Copies of the records with their dollars checked. Done before the records of overlapping windows are merged:
        one row read as USD in one window and as `$` in the next would stay two rows."""
        return [self._checked(record) for record in records]

    @staticmethod
    def is_currency(field: RecordField) -> bool:
        return field.type == "string" and bool(_CURRENCY_NAME.search(field.name))

    def _checked(self, record: dict[str, RecordValue]) -> dict[str, RecordValue]:
        changes = {name: meant for name in self.names if (meant := self._meant(record.get(name)))}
        self.changed += len(changes)
        return record | changes

    def _meant(self, value: RecordValue) -> str | None:
        """None keeps the answer. A spelling of USD such as "US$" stays as written where the document supports USD."""
        written = value.strip() if isinstance(value, str) else ""
        if _US_DOLLAR.fullmatch(written):
            return None if self.meaning.us_dollar == US_DOLLAR else self.meaning.us_dollar
        if _BARE_DOLLAR.fullmatch(written):
            return None if self.meaning.bare_dollar == written else self.meaning.bare_dollar
        return None

    @staticmethod
    def _meaning(text: str) -> DollarMeaning:
        prints_us_dollar = bool(_PRINTS_US_DOLLAR.search(text))
        has_us_address = bool(_US_ZIP_CODE.search(text) or _US_STATE.search(text))
        if DollarCurrencyCheck._charges_canadian_tax(text):
            if prints_us_dollar:
                return DollarMeaning()
            code = UNKNOWN_DOLLAR if has_us_address else CANADIAN_DOLLAR
            return DollarMeaning(code, code)
        taxed_abroad = bool(_TAX_UNKNOWN_IN_THE_US.search(text))
        if prints_us_dollar:
            return DollarMeaning(US_DOLLAR, None if taxed_abroad else US_DOLLAR)
        if has_us_address and not taxed_abroad:
            return DollarMeaning(US_DOLLAR, None if _CANADIAN_ADDRESS.search(text) else US_DOLLAR)
        return DollarMeaning(UNKNOWN_DOLLAR, None) if _PRINTS_DOLLAR.search(text) else DollarMeaning()

    @staticmethod
    def _charges_canadian_tax(text: str) -> bool:
        """Taxes rather than an address alone, which on an invoice may be the customer's."""
        charged = any(
            not _TIME_OF_DAY.search(text[max(0, tax.start() - _TIME_CHARACTERS) : tax.start()])
            for tax in _CANADIAN_TAX.finditer(text)
        )
        if charged or not _SHARED_TAX.search(text):
            return charged
        return bool(_CANADIAN_ADDRESS.search(text) or _PROVINCIAL_TAX.search(text))
