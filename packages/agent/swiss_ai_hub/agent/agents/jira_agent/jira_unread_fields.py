import re
from typing import Annotated, ClassVar

_KEY = r"(?-i:[A-Z][A-Z0-9_]*-\d+)"
_SENTENCE = r"[^.?!]{0,60}"


class JiraUnreadFields:
    """Whether a request asks about a field the agent never reads: comments, attachments, change history, reporter or
    assignee. A model told that these are not available still answered that the tickets "contain no" comments, so the
    user then sees a fixed sentence beside the answer saying they were not read.

    Whole words in English, German, French and Italian, narrow enough that release-notes requests ("changelog",
    "Comment les versions …", "im Anhang", "reported by customers") match nothing. A product feature named like such a
    field ("reporter dashboard", "attachments upload") still matches, and the sentence it shows is true.
    """

    PATTERN: ClassVar[re.Pattern[str]] = re.compile(
        "|".join(
            [
                r"\bcomments\b",
                r"\b(?:a|any|the|no|maintainer|last)\s+comment\b",
                r"\bcomment\s+(?:from|by|on|saying)\b",
                r"\breporter\b",
                r"\breported\s+by\s+whom\b",
                rf"\bwho\b{_SENTENCE}\breported\b",
                r"\bauthors?\b",
                r"\bassignee\b",
                rf"\bwho\b{_SENTENCE}\bassigned\b",
                r"\battachments?\b",
                r"\battached\s+files?\b",
                r"\bchange\s+history\b",
                rf"\bwhat\b{_SENTENCE}\bdiscussed\b",
                rf"\bdiscussed\s+(?:on|in|about)\s+{_KEY}",
                rf"\bdiscussions?\s+(?:of|on|in|about)\s+(?:{_KEY}|the\s+ticket\b)",
                r"\bkommentare?n?\b",
                r"\bkommentiert\b",
                r"\bmelder(?:in)?\b",
                rf"\bwer\b{_SENTENCE}\bgemeldet\b",
                r"\bautor(?:in)?\b",
                r"\bersteller(?:in)?\b",
                r"\bbearbeiter(?:in)?\b",
                rf"\bwem\b{_SENTENCE}\bzugewiesen\b",
                r"\banhänge\b",
                r"\bänderungsverlauf\b",
                r"\bänderungshistorie\b",
                rf"\bwas\b{_SENTENCE}\bdiskutiert\b",
                rf"\bdiskussion\s+(?:zu|in|über)\s+(?:{_KEY}|dem\s+ticket\b)",
                r"\bcommentaires?\b",
                r"\brapporteur\b",
                rf"\bqui\b{_SENTENCE}\bsignalé",
                r"\bauteur\b",
                rf"\bà\s+qui\b{_SENTENCE}\bassigné",
                r"\bpièces?\s+jointes?\b",
                r"\bhistorique\s+des\s+modifications\b",
                rf"\bqu{_SENTENCE}\bdiscuté",
                rf"\bdiscussion\s+(?:sur|de|dans)\s+(?:{_KEY}|le\s+ticket\b)",
                r"\bcomment[oi]\b",
                r"\bcommentat[oi]\b",
                rf"\bchi\b{_SENTENCE}\bsegnalat",
                r"\bautore\b",
                rf"\ba\s+chi\b{_SENTENCE}\bassegnat",
                r"\ballegati?\b",
                r"\bcronologia\s+delle\s+modifiche\b",
                rf"\bcosa\b{_SENTENCE}\bdiscuss",
                rf"\bdiscussione\s+(?:su|di|in)\s+(?:{_KEY}|il\s+ticket\b)",
            ]
        ),
        re.IGNORECASE,
    )

    @classmethod
    def asked_in(cls, request: Annotated[str, "The user's message"]) -> bool:
        return cls.PATTERN.search(request) is not None
