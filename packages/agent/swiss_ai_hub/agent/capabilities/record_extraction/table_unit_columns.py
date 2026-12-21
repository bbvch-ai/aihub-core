import re
import unicodedata

from swiss_ai_hub.agent.capabilities.record_extraction.table_number import TableNumber

# A unit is a short word or code ("CHF", "kg", "Stk"); a column of longer or more varied text names something else.
MAX_UNIT_CHARACTERS = 12
# A column named for a currency may write it out ("Schweizer Franken", "franchi svizzeri").
MAX_NAMED_UNIT_CHARACTERS = 24
MAX_UNIT_VALUES = 20
# Share of a column's values that must read as a known currency or unit when its name does not say it holds one.
KNOWN_SHARE = 0.9
_WORDS = re.compile(r"[^\W\d_]+")
_DIGIT = re.compile(r"\d")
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
    "usd": "$|us$|dollar|dollars|us dollar|us-dollar|us-dollars",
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
    def per_amount(columns: list[str], rows: list[list[str]], amounts: list[int]) -> dict[int, list[int]]:
        """For each amount column, the mixed unit columns its figures are split by: its own unit column only, so an
        amount in CHF throughout is not split by the kg and t of a quantity beside it. The unit columns are found
        once, as every pass reads the whole table and the column sums are computed on the agent's event loop."""
        units = TableUnitColumns.of(columns, rows)
        mixed = set(TableUnitColumns._mixed_of(rows, units))
        return {
            amount: [unit for unit in TableUnitColumns.of_amount(columns, units, amount) if unit in mixed]
            for amount in amounts
        }

    @staticmethod
    def of_amount(columns: list[str], units: list[int], amount: int) -> list[int]:
        """The unit columns an amount belongs to: the one named after it ("Net amount currency" for "Net amount",
        as the schema prompt names it), else the one right after it, else every one, so that a table of net, VAT and
        gross with a currency each, or of an amount and a quantity in kg, splits each figure by its own unit only and
        nothing is ever added across units. Named after it means its name followed by a currency or unit word only:
        "Total quantity unit" belongs to "Total quantity", and taken for "Total" it split CHF and EUR amounts by kg."""
        name = TableUnitColumns._spaced(columns[amount])
        named = [
            index
            for index in units
            if (unit_name := TableUnitColumns._spaced(columns[index])).startswith(f"{name} ")
            and TableUnitColumns._named(unit_name.removeprefix(f"{name} "))
        ]
        if named:
            return named[:1]
        if amount + 1 in units:
            return [amount + 1]
        return units

    @staticmethod
    def _spaced(name: str) -> str:
        return TableUnitColumns.folded(name.replace("_", " "))

    @staticmethod
    def _mixed_of(rows: list[list[str]], units: list[int]) -> list[int]:
        return [index for index in units if len(TableUnitColumns._units(rows, index)) > 1]

    @staticmethod
    def of(columns: list[str], rows: list[list[str]]) -> list[int]:
        return [index for index, name in enumerate(columns) if TableUnitColumns._holds_units(name, rows, index)]

    @staticmethod
    def _holds_units(name: str, rows: list[list[str]], index: int) -> bool:
        values = [row[index].strip() for row in rows if row[index].strip()]
        distinct = set(values)
        named = TableUnitColumns._named(name)
        longest = MAX_NAMED_UNIT_CHARACTERS if named else MAX_UNIT_CHARACTERS
        if not distinct or not all(TableUnitColumns._unit_shaped(value, longest) for value in distinct):
            return False
        if len({TableUnitColumns.canonical(value) for value in distinct}) > MAX_UNIT_VALUES:
            return False
        if named:
            return True
        known = TableUnitColumns._known_values(distinct)
        return sum(1 for value in values if value in known) >= KNOWN_SHARE * len(values)

    @staticmethod
    def _known_values(values: set[str]) -> set[str]:
        """The values that read as a currency or unit in a column whose name does not say it holds one. A code
        counts only where the column writes it in capitals somewhere ("try" or "pen" are words), and a single letter
        only beside a longer unit: sizes M and L are no metres and litres. A currency sign is no letter, so a column
        of € and $ alone is a currency column."""
        capitals = {value for value in values if value.isupper() and value in _CURRENCY_CODES}
        known = {value for value in values if value.upper() in capitals or TableUnitColumns._known_word(value)}
        if any(len(value) > 1 or not value.isalpha() for value in known):
            return known
        return set()

    @staticmethod
    def _units(rows: list[list[str]], index: int) -> set[str]:
        return {TableUnitColumns.canonical(row[index]) for row in rows if row[index].strip()}

    @staticmethod
    def _known_word(value: str) -> bool:
        folded = TableUnitColumns.folded(value)
        return folded in _KNOWN_WORDS or folded.removesuffix(".") in _KNOWN_WORDS

    @staticmethod
    def _unit_shaped(value: str, longest: int) -> bool:
        if len(value) > longest or TableNumber.parse(value) is not None:
            return False
        return not _DIGIT.search(value) or TableUnitColumns.folded(value) in _UNITS

    @staticmethod
    def _named(name: str) -> bool:
        folded = TableUnitColumns.folded(name)
        return folded.removesuffix(".") in _UNIT_NAMES or any(
            TableUnitColumns._currency_word(word) for word in _WORDS.findall(folded)
        )

    @staticmethod
    def _currency_word(word: str) -> bool:
        return word in _CURRENCY_WORDS or any(
            currency in word for currency in _CURRENCY_WORDS if len(currency) >= _COMPOUND_WORD_LENGTH
        )

    @staticmethod
    def canonical(text: str) -> str:
        """A currency or unit as rows of one are grouped: "CHF", "Fr." and "Franken" are one currency, "Stk." and
        "Stück" one unit. Any other text is only folded, so a vendor or product keeps its own name."""
        folded = TableUnitColumns.folded(text)
        bare = folded.removesuffix(".")
        if folded in _CANONICAL or bare in _CANONICAL:
            return _CANONICAL.get(folded, _CANONICAL.get(bare, bare))
        return bare if bare in _KNOWN_WORDS else folded

    @staticmethod
    def shown(text: str) -> str:
        """How a group of rows names its currency: by its code, since a group of CHF, Fr. and Franken named as its
        first row spells it read "SFr." for the total and "Franken" for one vendor, as if they were other currencies.
        A unit or any other text keeps the spelling of the row, and so does a word in lower case ("try")."""
        written = text.strip()
        folded = TableUnitColumns.folded(written)
        spelled = folded in _CANONICAL or folded.removesuffix(".") in _CANONICAL or written.isupper()
        canonical = TableUnitColumns.canonical(written).upper()
        return canonical if spelled and canonical in _CURRENCY_CODES else written

    @staticmethod
    def folded(text: str) -> str:
        """Compared without accents, case or extra spaces: "Währung" and "WAHRUNG" are one name, "chf" and "CHF" one
        currency. The aggregation groups rows by the same folding, so a column it calls mixed splits into the same
        groups."""
        decomposed = unicodedata.normalize("NFKD", text)
        bare = "".join(character for character in decomposed if not unicodedata.combining(character))
        return " ".join(bare.split()).casefold()
