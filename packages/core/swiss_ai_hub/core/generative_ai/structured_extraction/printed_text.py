import html
import re
import unicodedata
from typing import Annotated

_TAG = re.compile(r"<(?:/?[a-zA-Z]|!)[^<>]{0,200}>")
_HYPHENATED_LINE_BREAK = re.compile(r"(?<=\w)-[ \t]*\n[ \t]*(?=[^\W\d])")
_DASHES = re.compile(r"[\u2010-\u2015]")
_NUMBER_MARK = r"(?:(?:no|nr|number|nummer|numéro|numero)\b|n°|n(?=\.))"
_WORD = r"[^\W\d]++"
_THEN_A_NUMBER = r"(?=[\s:|]*[\w/-]*\d)"
_ISO_DATE = r"\d{4}-\d{2}-\d{2}\b"
_REFERENCE = rf"(?!{_ISO_DATE})(?=[\w/-]*\d)[\w/-]{{4,}}+(?![.,'’]\d|\s*(?:chf|eur|usd|gbp|fr\b|€|\$|£))"
_REFERENCE_NUMBERS = re.compile(
    rf"\b{_NUMBER_MARK}\.?\s+(?:(?:de |d'|di |of ){_WORD}|{_WORD}{_THEN_A_NUMBER})"
    rf"|\b{_WORD}\s+(?:no\.|nr\.|number\b|nummer\b|numéro\b|numero\b|n°|(?:no|nr|n\.){_THEN_A_NUMBER})"
    rf"|\b{_WORD}\s*:\s*(?={_REFERENCE})"
)


class PrintedText:
    """What a document prints, to tell a value read from it from one the model made up.

    Compared as a reader sees it: without markup, case, line breaks and hyphenation. A word that only names a number,
    as in "Order No. 4711" or "Auftrag: 4711", is left out, since nearly every invoice carries one and it says nothing
    about the kind of an item.
    """

    def __init__(self, text: Annotated[str, "The document as extracted, Markdown or HTML tables included"]) -> None:
        self._text = _REFERENCE_NUMBERS.sub(" ", self._comparable(text, cells=" | ")).replace("|", " ")
        self._text = " ".join(self._text.split())

    def has(self, value: Annotated[str, "A value of a record"]) -> bool:
        """As words of its own: "Auftrag" is not read out of the "Auftragsnummer" in an invoice's header."""
        comparable = " ".join(self._comparable(value, cells=" ").split())
        return bool(comparable) and bool(re.search(rf"(?<!\w){re.escape(comparable)}(?!\w)", self._text))

    @staticmethod
    def _comparable(text: str, cells: str) -> str:
        plain = unicodedata.normalize("NFKC", html.unescape(_TAG.sub(cells, text))).replace("\u00ad", "")
        joined = _HYPHENATED_LINE_BREAK.sub("", _DASHES.sub("-", plain))
        return " ".join(joined.replace("\\", "").replace("*", "").replace("|", cells).split()).casefold()
