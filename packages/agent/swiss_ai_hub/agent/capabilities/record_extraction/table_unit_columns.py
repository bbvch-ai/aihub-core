import re
import unicodedata

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

# A unit is a short word or code ("CHF", "kg", "Stk"); a column of longer or more varied text names something else.
MAX_UNIT_CHARACTERS = 12
MAX_UNIT_VALUES = 20
# Share of a column's values that must read as a known currency or unit when its name does not say it holds one.
KNOWN_SHARE = 0.9
_WORDS = re.compile(r"[^\W\d_]+")
_DIGIT = re.compile(r"\d")
# Words that make a column a currency column wherever they stand in its name ("Invoice currency", "Währung").
_CURRENCY_WORDS = frozenset(
    {
        "currency",
        "currencies",
        "ccy",
        "wahrung",
        "waehrung",
        "devise",
        "devises",
        "monnaie",
        "valuta",
        "valute",
        "divisa",
    }
)
# Whole names of a unit column; "unit" alone would also take "Business unit".
_UNIT_NAMES = frozenset(
    {
        "unit",
        "units",
        "uom",
        "unit of measure",
        "unit of measurement",
        "einheit",
        "masseinheit",
        "mengeneinheit",
        "unite",
        "unite de mesure",
        "unita",
        "unita di misura",
    }
)
_CURRENCY_CODES = frozenset(
    "CHF EUR USD GBP JPY CNY CAD AUD NZD SEK NOK DKK ISK PLN CZK HUF RON BGN RSD TRY RUB UAH INR SGD HKD KRW TWD THB "
    "MYR IDR PHP VND ZAR BRL MXN ARS CLP COP PEN ILS AED SAR QAR KWD EGP MAD NGN KES".split()
)
_CURRENCY_SIGNS = frozenset({"€", "$", "£", "¥", "fr", "fr.", "sfr", "sfr.", "euro", "euros", "dollar", "dollars"})
_UNITS = frozenset(
    "kg g mg t to tonne tonnes ton tons lb lbs oz l ltr liter litre liters litres ml cl hl m cm mm km m2 m3 qm "
    "pcs pc pce piece pieces stk stuck stueck pz pezzo pezzi box boxes carton cartons karton kartons pack packs pkg "
    "set sets pair pairs paar h hr hrs hour hours std stunde stunden day days tag tage jour jours giorno giorni".split()
)


class TableUnitColumns:
    """The columns of an extracted table that hold the currency or unit of its amounts. Amounts in CHF and EUR, or in
    kg and t, cannot be added: a total over a table of both read 593'218.77 and was quoted to the user as the grand
    total. Recognised by the column's name or by its values, so a table handed back by another agent is covered
    as well as one extracted here."""

    @staticmethod
    def mixed(columns: list[str], rows: list[list[str]]) -> list[int]:
        """The unit columns that hold more than one currency or unit in these rows. A row without one is not a
        second unit: it is most likely the same currency, left unwritten."""
        return [index for index in TableUnitColumns.of(columns, rows) if len(TableUnitColumns._units(rows, index)) > 1]

    @staticmethod
    def of(columns: list[str], rows: list[list[str]]) -> list[int]:
        return [index for index, name in enumerate(columns) if TableUnitColumns._holds_units(name, rows, index)]

    @staticmethod
    def _holds_units(name: str, rows: list[list[str]], index: int) -> bool:
        values = [row[index].strip() for row in rows if row[index].strip()]
        if not values or not all(TableUnitColumns._unit_shaped(value) for value in values):
            return False
        if len(TableUnitColumns._units(rows, index)) > MAX_UNIT_VALUES:
            return False
        if TableUnitColumns._named(name):
            return True
        known = sum(1 for value in values if TableUnitColumns._known(value))
        return known >= KNOWN_SHARE * len(values)

    @staticmethod
    def _units(rows: list[list[str]], index: int) -> set[str]:
        return {TableUnitColumns.folded(row[index]) for row in rows if row[index].strip()}

    @staticmethod
    def _unit_shaped(value: str) -> bool:
        return len(value) <= MAX_UNIT_CHARACTERS and TableNumber.parse(value) is None and not _DIGIT.search(value)

    @staticmethod
    def _named(name: str) -> bool:
        folded = TableUnitColumns.folded(name)
        return folded in _UNIT_NAMES or any(word in _CURRENCY_WORDS for word in _WORDS.findall(folded))

    @staticmethod
    def _known(value: str) -> bool:
        folded = TableUnitColumns.folded(value)
        return value.strip().upper() in _CURRENCY_CODES or folded in _CURRENCY_SIGNS or folded in _UNITS

    @staticmethod
    def folded(text: str) -> str:
        """Compared without accents, case or extra spaces: "Währung" and "WAHRUNG" are one name, "chf" and "CHF" one
        currency."""
        decomposed = unicodedata.normalize("NFKD", text)
        bare = "".join(character for character in decomposed if not unicodedata.combining(character))
        return " ".join(bare.split()).casefold()
