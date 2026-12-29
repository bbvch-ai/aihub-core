import re
import unicodedata
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DocumentType, DocumentTypeCatalog

_COLLECTION_WORD = (
    r"(?:collections?|knowledge[ -]?bases?|databases?|sammlung(?:en)?|(?:wissens)?datenbank(?:en)?|wissensbasis"
    r"|bases? de (?:connaissances|données)|raccolt[ae]|collezion[ei]|bas[ei] di conoscenza|banc(?:a|he) dati)"
)
_NAMING = r"(?:named|called|namens|genannt|mit (?:dem )?namen|nommées?|appelées?|du nom de|chiamat[ae]|di nome)"
_AND = r"(?:,|&|and|or|und|oder|et|ou|e|o)"
# Never a line break or a full stop: a name in the next line or sentence is not the collection's.
_GAP = r"[ \t\"'`*_„“”«»‹›‘’:#()\[\]–-]"
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


class WrittenCollection:
    """How a message writes a collection's name.

    Collections are often called what their documents are: "all contracts" names a type, "the collection contracts" a
    collection. A model's word for it is not enough to refuse a request, so the wording has to say it: the name stands
    next to a word for a collection, or is written as 'database/collection'. "Our collection of contracts" is neither.
    """

    @staticmethod
    def in_message(name: str, message: str) -> str | None:
        """The name as the message holds it; for a 'database/collection' the model joined itself, its last part."""
        for spelling in dict.fromkeys([name.strip(), name.strip().rsplit("/", 1)[-1]]):
            if spelling and re.search(WrittenCollection._whole(spelling), message, re.IGNORECASE):
                return spelling
        return None

    @staticmethod
    def is_clear(
        name: str,
        message: str,
        others: Annotated[list[str], "Names it may be listed with, as in 'collections a and b'"],
    ) -> bool:
        if WrittenCollection._is_path(name) and WrittenCollection.in_message(name, message) == name:
            return True
        target = WrittenCollection._whole(name)
        listed = "|".join(WrittenCollection._whole(other) for other in others if other != name) or r"(?!)"
        before = rf"\b{_COLLECTION_WORD}{_GAP}+(?:{_NAMING}{_GAP}+)?(?:(?:{listed}){_GAP}*{_AND}{_GAP}*)*{target}"
        after = rf"{target}{_GAP}+{_COLLECTION_WORD}\b"
        return any(re.search(pattern, message, re.IGNORECASE) for pattern in (before, after))

    @staticmethod
    def same_as(name: str) -> str:
        """The spelling two names are compared by: "Adrian Verträge" is adrian-vertraege."""
        segments = unicodedata.normalize("NFC", name).casefold().translate(_UMLAUTS).strip("/ ").split("/")
        return "/".join(re.sub(r"[\W_]+", "", segment) for segment in segments)

    @staticmethod
    def _is_path(name: str) -> bool:
        """'tangdrive/invoices', but not "contracts/invoices", which lists two types of document."""
        segments = name.split("/")
        if len(segments) < 2 or not all(segment.strip() for segment in segments):
            return False
        return not all(WrittenCollection._names_a_type(segment) for segment in segments)

    @staticmethod
    def _names_a_type(text: str) -> bool:
        """Also in a plural that changes its vowel, such as "Verträge"."""
        plain = "".join(letter for letter in unicodedata.normalize("NFD", text) if not unicodedata.combining(letter))
        return any(DocumentTypeCatalog.named_in(kind, spelling) for kind in DocumentType for spelling in (text, plain))

    @staticmethod
    def _whole(name: str) -> str:
        return rf"(?<!\w){r'\s+'.join(re.escape(word) for word in name.split())}(?!\w)"
