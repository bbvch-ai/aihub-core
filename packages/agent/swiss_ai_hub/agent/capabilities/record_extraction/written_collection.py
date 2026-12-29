import re
import unicodedata
from typing import Annotated

from swiss_ai_hub.core.generative_ai import DocumentType, DocumentTypeCatalog

# German compounds count, such as "Wissenssammlung", but a "Generalversammlung" is a meeting.
_COLLECTION_WORD = (
    r"(?:collections?(?: de connaissances?)?|knowledge[ -]?bases?|databases?"
    r"|\w*(?<!ver)(?<!an)sammlung(?:en)?|\w*datenbank(?:en)?|wissensbas(?:is|en)"
    r"|bases? de (?:connaissances?|données)"
    r"|(?:raccolt[ae]|collezion[ei])(?: di conoscenz[ae])?|bas[ei] di conoscenz[ae]|banc(?:a|he) dati)"
)
_FOLDER_WORD = r"(?:folders?|director(?:y|ies)|ordner[ns]?|verzeichnis(?:se[ns]?)?|dossiers?|répertoires?|cartell[ae])"
_NAMING = r"(?:named|called|namens|genannt|mit (?:dem )?namen|nommées?|appelées?|du nom de|chiamat[ae]|di nome)"
_AND = r"(?:,|&|and|or|und|oder|et|ou|e|o)"
_JOINED = r"(?:&|and|or|und|oder|et|ou|e|o)"
_LEADING = r"(?:from|in|of|the|aus|von|vom|im|der|den|dem|de|la|les|des|du|dans|da|dalla|dalle|della|delle|nella|nelle)"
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
        return WrittenCollection.is_called_collection(name, message, others)

    @staticmethod
    def is_called_collection(name: str, message: str, others: list[str]) -> bool:
        """Whether the name stands next to a word for a collection; a path alone may as well be a folder's."""
        others = [other for other in others if other != name]
        return WrittenCollection._is_beside(_COLLECTION_WORD, WrittenCollection._whole(name), message, others)

    @staticmethod
    def is_known_named(name: str, message: str, others: list[str]) -> bool:
        """Whether the message names a collection in scope as a place: clearly, or joined to another collection, as in
        "from invoices and from the collection contracts". The "invoices" of tangdrive/invoices is another one."""
        if WrittenCollection._is_path(name) and WrittenCollection.stands_alone(name, message):
            return True
        target = WrittenCollection._alone(name)
        joined = rf"{target}{_GAP}+{_JOINED}{_GAP}+(?:{_LEADING}{_GAP}+)*{_COLLECTION_WORD}\b"
        if re.search(joined, message, re.IGNORECASE):
            return True
        return WrittenCollection._is_beside(_COLLECTION_WORD, target, message, others)

    @staticmethod
    def is_folder_named(path: str, message: str) -> bool:
        """Whether the message names the folder as one: folders are often called what a supplier is."""
        if WrittenCollection._is_path(path) and WrittenCollection.stands_alone(path, message):
            return True
        return WrittenCollection._is_beside(_FOLDER_WORD, WrittenCollection._alone(path), message, [])

    @staticmethod
    def stands_alone(name: str, message: str) -> bool:
        """Whether the message holds the name, and not as the end of a longer path."""
        return re.search(WrittenCollection._alone(name), message, re.IGNORECASE) is not None

    @staticmethod
    def _is_beside(
        word: Annotated[str, "The pattern of the words for such a place"],
        target: Annotated[str, "The pattern of the name"],
        message: str,
        others: list[str],
    ) -> bool:
        # Longest first and atomic: a name two databases share could otherwise match in as many ways as it is listed,
        # which a message repeating it multiplies without end.
        longest_first = sorted(set(others), key=lambda other: (-len(other), other))
        listed = "|".join(WrittenCollection._whole(other) for other in longest_first) or r"(?!)"
        before = rf"\b{word}{_GAP}+(?:{_NAMING}{_GAP}+)?(?:(?>{listed}){_GAP}*{_AND}{_GAP}*)*{target}"
        after = rf"{target}{_GAP}+{word}\b"
        return any(re.search(pattern, message, re.IGNORECASE) for pattern in (before, after))

    @staticmethod
    def same_as(name: str) -> str:
        """The spelling two names are compared by: "Adrian Verträge" and adrian-vertraege are the same."""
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
    def _alone(name: str) -> str:
        return rf"(?<!\w/)(?<!/ ){WrittenCollection._whole(name)}"

    @staticmethod
    def _whole(name: str) -> str:
        return rf"(?<!\w){r'\s+'.join(re.escape(word) for word in name.split())}(?!\w)"
