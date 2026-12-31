import re
import unicodedata
from collections import Counter
from typing import Annotated

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

# A unit is a short word or code ("CHF", "kg", "Stk"), at the longest a currency written out ("franchi svizzeri").
MAX_UNIT_CHARACTERS = 24
# A column of more varied text names something else.
MAX_UNIT_VALUES = 20
# Share of a column's values that must read as a currency or unit when its name says it holds them.
NAMED_SHARE = 0.5
EMPTY = "(empty)"
# Share of a column's values that must read as a known currency or unit when its name does not say it holds one.
KNOWN_SHARE = 0.9
_WORDS = re.compile(r"[^\W\d_]+")
_DIGIT = re.compile(r"\d")
_NAME_SEPARATORS = re.compile(r"[\s_()\[\]/,:;-]+")
# Words that make a column a currency column wherever they stand in its name ("Invoice currency", "Währung"); the
# longer ones also inside a compound ("Rechnungswährung", "Währungscode").
_COMPOUND_WORD_LENGTH = 6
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
# Whole names of a unit column, a trailing full stop left off ("Einh."); "unit" alone would also take "Business unit".
_UNIT_NAMES = frozenset(
    {
        "unit",
        "units",
        "uom",
        "unit of measure",
        "unit of measurement",
        "einheit",
        "einh",
        "me",
        "masseinheit",
        "masseinh",
        "mengeneinheit",
        "mengeneinh",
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
    "set sets pair pairs paar h hr hrs hour hours std stunde stunden day days tag tage jour jours giorno giorni "
    "lfm pauschal pauschale psch pausch forfait forfettario".split()
)
# Spellings of one currency or unit, compared as one: Swiss documents write CHF, Fr. and Franken side by side, and a
# table of all three otherwise gave three totals of one currency, which the model may not add.
_SAME = {
    "chf": "fr|sfr|franken|schweizer franken|franc|francs|franc suisse|francs suisses|franco svizzero|franchi svizzeri",
    "eur": "€|euro|euros",
    "usd": "us$|us dollar|us dollars|us-dollar|us-dollars",
    # Not US dollars: the sign of more than twenty currencies, which an extracted table keeps where it cannot tell.
    "$": "dollar|dollars",
    "gbp": "£|pound|pounds|pfund",
    "stk": "pcs|pc|pce|piece|pieces|st|stuck|stueck|pz|pezzo|pezzi",
    "h": "hr|hrs|hour|hours|std|stunde|stunden|heure|heures|ora|ore",
    "tag": "day|days|tage|jour|jours|giorno|giorni",
    "t": "to|tonne|tonnes",
    "l": "ltr|liter|litre|liters|litres",
    "m2": "qm",
    "pauschal": "pauschale|psch|pausch|forfait|forfettario",
}
_CANONICAL = {spelling: canonical for canonical, spellings in _SAME.items() for spelling in spellings.split("|")}
_KNOWN_WORDS = _CURRENCY_SIGNS | _UNITS | _CANONICAL.keys()
# Known words that are as often something else: a canton, language or department (FR, HR, TO), a salutation (Fr., Hr.),
# a street or saint (St.).
_AMBIGUOUS_WORDS = frozenset({"fr", "hr", "st", "to"})
# How a column name states the currency of its amounts, beside a code in capitals. "Fr" without its full stop is left
# out, as "Umsatz FR" is the turnover of a canton or country.
_STATED_CURRENCIES = frozenset(
    {"chf", "sfr", "sfr.", "fr.", "franken", "francs", "eur", "€", "euro", "euros", "usd", "$", "us$", "gbp", "£"}
)
# How the name of a quantity ends ("Menge", "Liefermenge", "Total quantity"), and the words it may hold besides.
_QUANTITY_WORDS = (
    "quantity",
    "quantities",
    "qty",
    "quantite",
    "quantita",
    "menge",
    "mengen",
    "anzahl",
    "stuckzahl",
    "gewicht",
    "weight",
    "poids",
    "stunden",
    "hours",
    "heures",
)
_QUANTITY_FILLERS = frozenset(
    {"total", "totale", "net", "netto", "gross", "brutto", "ordered", "delivered", "bestellte", "gelieferte"}
)


class TableUnitColumns:
    """The columns of an extracted table that hold the currency or unit of its amounts. Amounts in CHF and EUR, or in
    kg and t, cannot be added: a total over a table of both read 593'218.77 and was quoted to the user as the grand
    total. Recognised by the column's name or by its values, so a table handed back by another agent is covered
    as well as one extracted here."""

    @staticmethod
    def mixed(columns: list[str], rows: list[list[str]]) -> list[int]:
        """The unit columns that hold more than one currency or unit in these rows. A row without one does not make
        a column mixed, since it is most likely the same currency left unwritten; once a column is mixed, though, such
        rows are kept apart as their own group, as nothing tells which currency they are in."""
        return TableUnitColumns._mixed_of(rows, TableUnitColumns.of(columns, rows))

    @staticmethod
    def per_amount(
        columns: list[str],
        rows: list[list[str]],
        amounts: list[int],
        matching: Annotated[
            list[list[str]] | None, "The rows the figures are over, when not all: a column is told by the whole table"
        ] = None,
    ) -> dict[int, list[int]]:
        """For each amount column, the mixed unit columns its figures are split by: its own only, so an amount in CHF
        throughout is not split by the kg and t of a quantity beside it. The unit columns are found once, as every
        pass reads the whole table and the column sums are computed on the agent's event loop."""
        units = TableUnitColumns.of(columns, rows)
        currencies = TableUnitColumns.currencies(columns, rows, units)
        mixed = set(TableUnitColumns._mixed_of(rows if matching is None else matching, units))
        return {
            amount: [unit for unit in TableUnitColumns.of_amount(columns, units, currencies, amount) if unit in mixed]
            for amount in amounts
        }

    @staticmethod
    def of_amount(
        columns: list[str],
        units: list[int],
        currencies: Annotated[list[int], "Those of the unit columns that hold currencies"],
        amount: int,
    ) -> list[int]:
        """The unit columns an amount belongs to: the one named after it ("Net amount currency" for "Net amount",
        as the schema prompt names it), else the one right after it, else every one, so that net, VAT and gross with a
        currency each are split by their own only and nothing is ever added across units. A price can stand before the
        unit it is for ("Preis, Einheit, Währung"), so an amount whose own column holds units is split by the
        currencies too; only a quantity, told by its name, is split by units alone. An amount whose name states its
        currency ("Betrag CHF") is in that one throughout, whatever currency the original amount beside it was in."""
        if TableUnitColumns._quantity(columns[amount]):
            units = [unit for unit in units if unit not in currencies]
            own = TableUnitColumns._own(columns, units, amount)
            return units if own is None else [own]
        named = TableUnitColumns._named_after(columns, units, amount)
        if named not in currencies and TableUnitColumns._states_its_currency(columns[amount]):
            return []
        own = TableUnitColumns._own(columns, units, amount)
        if own is None:
            return units
        return [own] if own in currencies else [own, *currencies]

    @staticmethod
    def _own(columns: list[str], units: list[int], amount: int) -> int | None:
        named = TableUnitColumns._named_after(columns, units, amount)
        return amount + 1 if named is None and amount + 1 in units else named

    @staticmethod
    def _named_after(columns: list[str], units: list[int], amount: int) -> int | None:
        """The unit column named as the amount followed by a currency or unit word only: "Total quantity unit" belongs
        to "Total quantity", and taken for "Total" it split CHF and EUR amounts by kg."""
        prefix = f"{TableUnitColumns._spaced(columns[amount])} "
        for index in units:
            name = TableUnitColumns._spaced(columns[index])
            if name.startswith(prefix) and TableUnitColumns._named(name.removeprefix(prefix)):
                return index
        return None

    @staticmethod
    def _quantity(name: str) -> bool:
        """Whether an amount is no money. Every word has to say so: "Preis pro Menge" is a price, and one taken for a
        quantity would have its currencies added up."""
        words = _WORDS.findall(TableUnitColumns._spaced(name))
        quantities = [word for word in words if word.endswith(_QUANTITY_WORDS)]
        return bool(quantities) and all(word in quantities or word in _QUANTITY_FILLERS for word in words)

    @staticmethod
    def _states_its_currency(name: str) -> bool:
        """Whether a name states one currency ("Betrag CHF", "Total (EUR)"). Extracted columns are named in lower case
        ("Betrag chf"), but only the common codes are read so: "try" and "pen" are words, and "FR" is a canton."""
        stated = set()
        for word in _NAME_SEPARATORS.split(name.strip()):
            folded = TableUnitColumns.folded(word)
            if word in _CURRENCY_CODES or folded in _STATED_CURRENCIES:
                stated.add(TableUnitColumns.canonical(word))
        return len(stated) == 1

    @staticmethod
    def _spaced(name: str) -> str:
        return TableUnitColumns.folded(name.replace("_", " "))

    @staticmethod
    def _mixed_of(rows: list[list[str]], units: list[int]) -> list[int]:
        return [index for index in units if len(TableUnitColumns._units(rows, index)) > 1]

    @staticmethod
    def of(columns: list[str], rows: list[list[str]]) -> list[int]:
        return [index for index in range(len(columns)) if TableUnitColumns.holds(columns, rows, index)]

    @staticmethod
    def currencies(columns: list[str], rows: list[list[str]], units: list[int]) -> list[int]:
        """The unit columns that hold currencies, by their name or because they hold several of them."""
        return [
            unit
            for unit in units
            if TableUnitColumns._named_for_a_currency(TableUnitColumns.folded(columns[unit]))
            or len({code for code in TableUnitColumns._units(rows, unit) if TableUnitColumns._is_currency(code)}) > 1
        ]

    @staticmethod
    def _is_currency(canonical: str) -> bool:
        return canonical.upper() in _CURRENCY_CODES or canonical in _CURRENCY_SIGNS

    @staticmethod
    def holds(columns: list[str], rows: list[list[str]], index: int) -> bool:
        """Whether a column holds currencies or units. In one named for them, cells that hold something else ("CHF
        5.00", a remark) stay a group of their own: a single one of them otherwise turned the split off, and all 240
        amounts of the table were added up. Most cells still have to read as units, since "Currency" may also head
        amounts."""
        values = Counter(row[index].strip() for row in rows if row[index].strip())
        if TableUnitColumns._named(columns[index]):
            units, share = {value for value in values if TableUnitColumns._unit_shaped(value)}, NAMED_SHARE
        else:
            units, share = TableUnitColumns._known_values(set(values)), KNOWN_SHARE
        if not units or len({TableUnitColumns.canonical(value) for value in units}) > MAX_UNIT_VALUES:
            return False
        return sum(values[value] for value in units) >= share * values.total()

    @staticmethod
    def _known_values(values: set[str]) -> set[str]:
        """The values that read as a currency or unit in a column whose name does not say it holds one. A code
        counts only where the column writes it in capitals somewhere ("try" or "pen" are words), and a word that is
        as often something else only beside one that is not: sizes M and L are no metres and litres, the canton FR no
        franc, the department HR no hour. A currency sign is never something else, so a column of € and $ alone is a
        currency column."""
        capitals = {value for value in values if value.isupper() and value in _CURRENCY_CODES}
        known = {value for value in values if value.upper() in capitals or TableUnitColumns._known_word(value)}
        return known if any(not TableUnitColumns._ambiguous(value) for value in known) else set()

    @staticmethod
    def _ambiguous(value: str) -> bool:
        bare = TableUnitColumns.folded(value).removesuffix(".")
        return bare in _AMBIGUOUS_WORDS or (len(bare) == 1 and bare.isalpha())

    @staticmethod
    def _units(rows: list[list[str]], index: int) -> set[str]:
        return {TableUnitColumns.canonical(row[index]) for row in rows if row[index].strip()}

    @staticmethod
    def _known_word(value: str) -> bool:
        folded = TableUnitColumns.folded(value)
        return folded in _KNOWN_WORDS or folded.removesuffix(".") in _KNOWN_WORDS

    @staticmethod
    def _unit_shaped(value: str) -> bool:
        if len(value) > MAX_UNIT_CHARACTERS or TableNumber.parse(value) is not None:
            return False
        return not _DIGIT.search(value) or TableUnitColumns.folded(value) in _UNITS

    @staticmethod
    def _named(name: str) -> bool:
        folded = TableUnitColumns.folded(name)
        return folded.removesuffix(".") in _UNIT_NAMES or TableUnitColumns._named_for_a_currency(folded)

    @staticmethod
    def _named_for_a_currency(folded: str) -> bool:
        return any(TableUnitColumns._currency_word(word) for word in _WORDS.findall(folded))

    @staticmethod
    def _currency_word(word: str) -> bool:
        return word in _CURRENCY_WORDS or any(
            currency in word for currency in _CURRENCY_WORDS if len(currency) >= _COMPOUND_WORD_LENGTH
        )

    @staticmethod
    def canonical(text: str) -> str:
        """A currency or unit as rows of one are grouped: "CHF", "Fr." and "Franken" are one currency, "Stk." and
        "Stück" one unit. For the cells of a unit column only: elsewhere FR is a canton and H a department."""
        folded = TableUnitColumns.folded(text)
        bare = folded.removesuffix(".")
        if folded in _CANONICAL or bare in _CANONICAL:
            return _CANONICAL.get(folded, _CANONICAL.get(bare, bare))
        return bare if bare in _KNOWN_WORDS else folded

    @staticmethod
    def label(text: str) -> str:
        """How a cell of a unit column names its group of rows: a cell that holds no currency or unit in brackets and
        cut, so "100 (CHF 5.00)" is not read as an amount."""
        written = text.strip()
        if not written:
            return EMPTY
        if not TableUnitColumns.is_remark(written):
            return TableUnitColumns.shown(written)
        cut = written if len(written) <= MAX_UNIT_CHARACTERS else f"{written[: MAX_UNIT_CHARACTERS - 1]}…"
        return f"({cut})"

    @staticmethod
    def is_remark(text: str) -> bool:
        """Whether a cell of a unit column holds something else than a currency or unit, such as "see page 4"."""
        written = text.strip()
        return bool(written) and not TableUnitColumns._unit_shaped(written)

    @staticmethod
    def shown(text: str) -> str:
        """How a group of rows names its currency: by its code, since a group of CHF, Fr. and Franken named as its
        first row spells it read "SFr." for the total and "Franken" for one vendor, as if they were other currencies.
        A unit or any other text keeps the spelling of the row, and so does a word in lower case ("try")."""
        written = text.strip()
        folded = TableUnitColumns.folded(written)
        spelled = folded in _CANONICAL or folded.removesuffix(".") in _CANONICAL or written.isupper()
        canonical = TableUnitColumns.canonical(written).upper()
        return canonical if spelled and (canonical in _CURRENCY_CODES or canonical == "$") else written

    @staticmethod
    def folded(text: str) -> str:
        """Compared without accents, case or extra spaces: "Währung" and "WAHRUNG" are one name, "chf" and "CHF" one
        currency. The aggregation groups rows by the same folding, so a column it calls mixed splits into the same
        groups."""
        decomposed = unicodedata.normalize("NFKD", text)
        bare = "".join(character for character in decomposed if not unicodedata.combining(character))
        return " ".join(bare.split()).casefold()
