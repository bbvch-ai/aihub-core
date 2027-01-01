import calendar
import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.generative_ai.document.classification.amount_text_parser import AmountTextParser
from swiss_ai_hub.core.generative_ai.document.classification.attribute_value_type import AttributeValueType
from swiss_ai_hub.core.generative_ai.document.classification.currency_text_parser import CurrencyTextParser
from swiss_ai_hub.core.generative_ai.document.classification.date_precision import DatePrecision
from swiss_ai_hub.core.generative_ai.document.classification.document_attribute import DocumentAttribute
from swiss_ai_hub.core.generative_ai.document.classification.document_attribute_definition import (
    DocumentAttributeDefinition,
)
from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.document.classification.document_type_catalog import DocumentTypeCatalog
from swiss_ai_hub.core.generative_ai.document.classification.normalized_date import NormalizedDate
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_verdict import DocumentMetadataVerdict
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_verdict import PathDateVerdict

type _StoredValues = dict[str, str | float | list[str] | None]

SIMILAR_TEXT_RATIO = 0.8
_WORD = re.compile(r"\w+")
_NUMBER = re.compile(r"\d[\d'’.,]*")
# Below the 500 characters a content search accepts, with room for the word bounds around the names.
_NAME_PATTERN_CHARACTERS = 400


class DocumentAttributeCondition(BaseModel):
    """One condition on an attribute ingestion's classification stored, matched by code against the stored value.

    Text matches when the value contains it, case ignored, since a request names "Hooli" where the document says
    "Hooli AG". Dates and amounts match a range, a stored date by the whole span it covers ("März 2025"), so a value
    that overlaps the range is kept. A condition is matched only after `readable()` brought it into one form.
    """

    model_config = ConfigDict(json_schema_mode_override="validation")

    attribute: Annotated[DocumentAttribute, Field(description="The attribute the condition is on.")]
    contains: Annotated[
        str | None,
        Field(
            description="Text the value contains, case ignored, e.g. 'Hooli' for the issuer or the parties, 'CHF' for "
            "the currency; null for a date or an amount."
        ),
    ] = None
    at_least: Annotated[
        str | None,
        Field(description="Lowest value of a date (YYYY-MM-DD) or an amount (a number); null when open or for text."),
    ] = None
    at_most: Annotated[
        str | None,
        Field(description="Highest value of a date (YYYY-MM-DD) or an amount (a number); null when open or for text."),
    ] = None
    currency: Annotated[
        str | None,
        Field(
            description="The currency an amount is stated in, as its ISO code, e.g. 'CHF' for 'over CHF 10'000'; null "
            "when the request names none, and always for a date or text."
        ),
    ] = None

    @property
    def definition(self) -> DocumentAttributeDefinition:
        return DocumentTypeCatalog.attribute_definition(self.attribute)

    def readable(self) -> Self | None:
        """The condition in the one form `verdict` compares, or None when it states nothing code can compare: no text
        for a text attribute, or no readable bound for a date or an amount."""
        match self.definition.value_type:
            case AttributeValueType.DATE | AttributeValueType.PERIOD:
                return self._readable_dates()
            case AttributeValueType.AMOUNT:
                return self._readable_amounts()
            case _:
                text = (self.contains or "").strip()
                return (
                    self.model_copy(update={"contains": text, "at_least": None, "at_most": None, "currency": None})
                    if text
                    else None
                )

    def stated_in(self, text: Annotated[str | None, "Words of the request, e.g. its row condition"]) -> bool:
        """Whether the text names this condition's value: one of its texts at the start of a word, or one of its amount
        bounds. Dates are not looked for, since a request words them in too many ways."""
        if not text:
            return False
        if self.contains is not None:
            words = " " + DocumentAttributeCondition._words(text)
            wanted = [DocumentAttributeCondition._words(part) for part in self.contains.split("|")]
            return any(re.search(rf"(?<!\w){re.escape(part)}", words) for part in wanted if part)
        if self.definition.value_type is not AttributeValueType.AMOUNT:
            return False
        bounds = {float(bound) for bound in (self.at_least, self.at_most) if bound is not None}
        stated = {AmountTextParser.parse(number) for number in _NUMBER.findall(text)}
        return bool(bounds & stated)

    def name_patterns(self) -> list[str]:
        """Regular expressions, any of which finds one of the wanted names in a document's text; empty for a condition
        on anything but a party's name. Whole words only, so "dm" is not found in "admin", with any punctuation
        between them and an optional apostrophe before a final s, so "McDonald's" and "McDonalds" both find
        "mcdonalds.de". Several patterns where the names together are longer than one search takes."""
        if not self.definition.names_a_party or self.contains is None:
            return []
        names = [DocumentAttributeCondition._name_pattern(part) for part in self.contains.split("|")]
        groups: list[list[str]] = []
        for name in dict.fromkeys(name for name in names if 0 < len(name) <= _NAME_PATTERN_CHARACTERS):
            if groups and len("|".join([*groups[-1], name])) <= _NAME_PATTERN_CHARACTERS:
                groups[-1].append(name)
            else:
                groups.append([name])
        return [rf"(?<![^\W_])(?:{'|'.join(group)})(?![^\W_])" for group in groups]

    def verdict(self, document: KnowledgeDocumentSummary) -> DocumentMetadataVerdict:
        """A type the attribute does not apply to stored no value for it, so the document is unknown, like an empty
        value: its type may be wrong, and whether a type fits the request is the type filter's to say."""
        if document.document_type not in DocumentType or not self._applies_to(document.document_type):
            return DocumentMetadataVerdict.UNKNOWN
        values = document.document_attributes
        definition = self.definition
        match definition.value_type:
            case AttributeValueType.DATE:
                return self._date_verdict(self._stored_date(values, definition))
            case AttributeValueType.PERIOD:
                return self._period_verdict(values, definition)
            case AttributeValueType.AMOUNT:
                return self._amount_verdict(values.get(definition.key), values)
            case _:
                return self._text_verdict(values.get(definition.key))

    def _applies_to(self, type_name: str) -> bool:
        if type_name not in DocumentType:
            return False
        return self.attribute in DocumentTypeCatalog.type_definition(DocumentType(type_name)).attributes

    def _readable_dates(self) -> Self | None:
        """A bound the model wrote that names no date drops the condition rather than the request: the condition stays
        in the user's words in the document condition, so the judge still reads it."""
        try:
            period = PathDateRange.written(self.at_least, self.at_most)
        except ValueError:
            return None
        if period is None:
            return None
        return self.model_copy(
            update={
                "contains": None,
                "at_least": period.start.isoformat() if period.start else None,
                "at_most": period.end.isoformat() if period.end else None,
                "currency": None,
            }
        )

    def _readable_amounts(self) -> Self | None:
        """The currency is read from its own field or from a bound written with it ("CHF 10'000"); a currency named but
        not readable drops the condition, since comparing the bare number would mix currencies."""
        low, high = AmountTextParser.parse(self.at_least), AmountTextParser.parse(self.at_most)
        unreadable = (self.at_least and low is None) or (self.at_most and high is None)
        if unreadable or (low is None and high is None):
            return None
        if low is not None and high is not None and low > high:
            return None
        currency = (
            CurrencyTextParser.parse(self.currency)
            or CurrencyTextParser.parse(self.at_least)
            or CurrencyTextParser.parse(self.at_most)
        )
        if (self.currency or "").strip() and currency is None:
            return None
        return self.model_copy(
            update={
                "contains": None,
                "at_least": DocumentAttributeCondition._amount_text(low),
                "at_most": DocumentAttributeCondition._amount_text(high),
                "currency": currency,
            }
        )

    @staticmethod
    def _amount_text(amount: float | None) -> str | None:
        """The amount as plain digits, never in exponent notation, so the form and the summary read it as written."""
        return None if amount is None else format(amount, "f").rstrip("0").rstrip(".")

    def _date_verdict(self, stored: NormalizedDate | None) -> DocumentMetadataVerdict:
        if stored is None:
            return DocumentMetadataVerdict.UNKNOWN
        wanted = PathDateRange.written(self.at_least, self.at_most)
        if wanted is None or wanted.verdict_of(stored) is not PathDateVerdict.OUTSIDE:
            return DocumentMetadataVerdict.MATCH
        return DocumentMetadataVerdict.EXCLUDED

    def _amount_verdict(self, stored: object, values: _StoredValues) -> DocumentMetadataVerdict:
        """An amount in another currency, or one whose currency was not recorded, is unknown: nothing here converts
        currencies, and the bare numbers say nothing about each other."""
        if not isinstance(stored, int | float):
            return DocumentMetadataVerdict.UNKNOWN
        if self.currency is not None:
            stored_currency = values.get(DocumentTypeCatalog.attribute_definition(DocumentAttribute.CURRENCY).key)
            if not isinstance(stored_currency, str) or stored_currency.upper() != self.currency:
                return DocumentMetadataVerdict.UNKNOWN
        too_low = self.at_least is not None and stored < float(self.at_least)
        too_high = self.at_most is not None and stored > float(self.at_most)
        return DocumentMetadataVerdict.EXCLUDED if too_low or too_high else DocumentMetadataVerdict.MATCH

    def _text_verdict(self, stored: object) -> DocumentMetadataVerdict:
        """Punctuation is ignored and `|` separates alternatives, as a model writes "ACME-2025-001|ACME-2025-003". A
        value that only resembles the text is unknown, not excluded: ingestion reads names off scans and headings, so
        "Hooli" may be stored as "Hooi AG", and the judge reads the document itself. A freely worded value (a
        jurisdiction, a notice period) is never excluded by its wording: "Swiss" names a jurisdiction stored as
        "Switzerland", "Zürich" or "Schweiz" alike, so only the judge can tell."""
        items = [stored] if isinstance(stored, str) else stored if isinstance(stored, list) else []
        texts = [DocumentAttributeCondition._words(item) for item in items if isinstance(item, str)]
        texts = [text for text in texts if text]
        if not texts:
            return DocumentMetadataVerdict.UNKNOWN
        alternatives = [DocumentAttributeCondition._words(part) for part in (self.contains or "").split("|")]
        alternatives = [wanted for wanted in alternatives if wanted]
        if any(wanted in text for wanted in alternatives for text in texts):
            return DocumentMetadataVerdict.MATCH
        if self.definition.freely_worded:
            return DocumentMetadataVerdict.UNKNOWN
        if any(DocumentAttributeCondition._resembles(wanted, text) for wanted in alternatives for text in texts):
            return DocumentMetadataVerdict.UNKNOWN
        return DocumentMetadataVerdict.EXCLUDED

    @staticmethod
    def _words(text: str) -> str:
        return " ".join(_WORD.findall(text.casefold()))

    @staticmethod
    def _name_pattern(name: str) -> str:
        words = _WORD.findall(unicodedata.normalize("NFC", name))
        return r"[\W_]{0,3}".join(re.sub(r"(?<=\w\w)(s)$", r"['’]?\1", word, flags=re.IGNORECASE) for word in words)

    @staticmethod
    def _resembles(wanted: str, text: str) -> bool:
        """Whether some run of as many words in the text is spelled nearly like the wanted text."""
        words, size = text.split(), len(wanted.split())
        runs = [" ".join(words[start : start + size]) for start in range(max(1, len(words) - size + 1))]
        return any(SequenceMatcher(None, wanted, run).ratio() >= SIMILAR_TEXT_RATIO for run in runs)

    @staticmethod
    def _stored_date(values: _StoredValues, definition: DocumentAttributeDefinition) -> NormalizedDate | None:
        """The span a stored date covers: the value is its first day, the precision says how far it reaches."""
        start, precision = values.get(definition.key), values.get(definition.precision_key)
        if not isinstance(start, str):
            return None
        first = date.fromisoformat(start)
        stated = DatePrecision(precision) if precision in DatePrecision else DatePrecision.DAY
        months = {DatePrecision.DAY: 0, DatePrecision.MONTH: 1, DatePrecision.QUARTER: 3, DatePrecision.YEAR: 12}
        if stated is DatePrecision.DAY:
            return NormalizedDate(start=first, end=first, precision=stated)
        last_month = first.month + months[stated] - 1
        year, month = first.year + (last_month - 1) // 12, (last_month - 1) % 12 + 1
        last = date(year, month, calendar.monthrange(year, month)[1])
        return NormalizedDate(start=first, end=last, precision=stated)

    def _period_verdict(
        self, values: _StoredValues, definition: DocumentAttributeDefinition
    ) -> DocumentMetadataVerdict:
        """A period stating one end only ("ab Juni 2024", a term "auf unbestimmte Zeit") may reach any way past it, so
        it matches when that end lies in the range and is excluded only when that end alone puts it outside: a start
        after the range, an end before it. Otherwise it is unknown, and the judge reads the condition in words."""
        start, end = values.get(definition.start_key), values.get(definition.end_key)
        first = date.fromisoformat(start) if isinstance(start, str) else None
        last = date.fromisoformat(end) if isinstance(end, str) else None
        if first is not None and last is not None:
            return self._date_verdict(NormalizedDate(start=first, end=last, precision=DatePrecision.DAY))
        known = first or last
        if known is None:
            return DocumentMetadataVerdict.UNKNOWN
        day = NormalizedDate(start=known, end=known, precision=DatePrecision.DAY)
        if self._date_verdict(day) is DocumentMetadataVerdict.MATCH:
            return DocumentMetadataVerdict.MATCH
        starts_after = first is not None and self.at_most is not None and first > date.fromisoformat(self.at_most)
        ends_before = last is not None and self.at_least is not None and last < date.fromisoformat(self.at_least)
        return DocumentMetadataVerdict.EXCLUDED if starts_after or ends_before else DocumentMetadataVerdict.UNKNOWN
