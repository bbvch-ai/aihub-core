import re
import unicodedata
from typing import ClassVar


class ReceiptKind:
    """Tells from the words for one record whether it is one whole receipt or invoice.

    Decided in code, because a model asked for it while it designed the columns said yes for payments, contracts and
    line items too. A kind this does not know counts as no receipt, and the prompt then stays general.
    """

    # A bill by name only: goods, a calculation, or a statement of many purchases.
    _OTHER_BILL: ClassVar[re.Pattern[str]] = re.compile(
        r"\bbills? of (materials?|lading|quantities|exchange|sale)\b|\bcredit card bills?\b"
    )
    # English and German end with what the thing is: a "Hilton receipt" is one, an "invoice line item" is not. An
    # "Abrechnung" is a statement of several amounts, such as a credit card's, and a "Berechnung" is a calculation.
    _NAMED_LAST_ENGLISH: ClassVar[re.Pattern[str]] = re.compile(r"\b(receipt|invoice|bill)s?$")
    _NAMED_LAST_GERMAN: ClassVar[re.Pattern[str]] = re.compile(
        r"(beleg(e|en)?|(?<!ab|be)rechnung(en)?|quittung(en)?|kassen(bon|bons|zettel))$"
    )
    # French and Italian start with it: "facture d'hôtel" against "ligne de facture".
    _NAMED_FIRST: ClassVar[re.Pattern[str]] = re.compile(
        r"^(factures?|reçus?|tickets? de caisse|notes? d'hôtel|justificatifs?"
        r"|fattur[ae]|ricevut[ae]|scontrin[oi]|cont[oi] (dell'|di |d')(hotel|albergo))\b"
    )
    # What follows only narrows the thing down: "receipt from Hilton", "Position der Rechnung".
    _ADDITION_WORDS: ClassVar[tuple[str, ...]] = (
        *("of", "from", "for", "in", "on", "with", "by", "per", "at"),
        *("von", "vom", "aus", "für", "mit", "im", "bei", "pro", "der", "des", "einer", "eines"),
    )
    _ADDITION: ClassVar[re.Pattern[str]] = re.compile(rf"\s*(\(|,|\b({'|'.join(_ADDITION_WORDS)})\b).*$")

    @classmethod
    def matches(cls, record_kind: str | None) -> bool:
        words = " ".join(unicodedata.normalize("NFC", record_kind or "").casefold().replace("’", "'").split())
        if cls._OTHER_BILL.search(words):
            return False
        named_last = cls._ADDITION.sub("", words)
        return bool(
            cls._NAMED_LAST_ENGLISH.search(named_last)
            or cls._NAMED_LAST_GERMAN.search(named_last)
            or cls._NAMED_FIRST.search(words)
        )
