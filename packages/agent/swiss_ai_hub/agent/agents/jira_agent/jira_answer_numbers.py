import re
from collections.abc import Collection, Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated

_NUMBER = re.compile(r"\d+(?:['’.,\u202f\u00a0]\d+)*")
_GROUPED = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_THOUSANDS = re.compile(r"['’\u202f\u00a0]")
_DAY_MONTH_YEAR = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")
_LINK_TARGET = re.compile(r"\]\([^)]*\)")
_ADDRESS = re.compile(r"https?://\S+")
_KEY = re.compile(r"\b[A-Z][A-Z0-9_]*-\d+\b")
_LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)


class JiraAnswerNumbers:
    """Finds numbers of an answer that no tool returned, for the log only: a number the model worked out itself.

    It checks that a number occurs somewhere, not that it stands in the right place, so an answer without a finding
    is not proven right.
    """

    @classmethod
    def without_source(
        cls,
        answer: Annotated[str, "The answer, with typed conditions put back"],
        sources: Annotated[Sequence[str], "All tool results, those of earlier turns included, and the question"],
        versions: Annotated[Collection[str], "The names of the permitted projects' versions"],
        today: Annotated[date, "Today, which the prompt also gives"],
        counted_in_groups: Annotated[bool, "Whether a result gave numbers per value: a value not in it has 0"] = False,
    ) -> list[str]:
        """As written in the answer, in its order."""
        given = "\n".join([*sources, today.isoformat()])
        written = [*cls._numbers(given, versions), *re.findall(r"\d+", " ".join(_ADDRESS.findall(given)))]
        known = {reading for number in written for reading in cls._readings(number)}
        as_written = set(written)
        if counted_in_groups:
            known.add(Decimal(0))
        return [
            number
            for number in cls._numbers(answer, versions)
            if number not in as_written and not cls._has_source(number, known)
        ]

    @classmethod
    def _has_source(cls, number: str, known: set[Decimal]) -> bool:
        readings = cls._readings(number)
        return not known.isdisjoint(readings) or any(
            cls._rounds_to(source, reading) for reading in readings for source in known
        )

    @staticmethod
    def _rounds_to(source: Decimal, reading: Decimal) -> bool:
        """59 % for 58.97 %, and 71 as well as 70 for 70.5."""
        places = -reading.as_tuple().exponent
        return -source.as_tuple().exponent > places and abs(source - reading) <= Decimal(5).scaleb(-places - 1)

    @staticmethod
    def _numbers(text: str, versions: Collection[str]) -> list[str]:
        """Without what only looks like a number: links, ticket keys, versions and the numbers of a list."""
        text = _KEY.sub(" ", _ADDRESS.sub(" ", _LINK_TARGET.sub("]", text)))
        for version in sorted(filter(None, versions), key=len, reverse=True):
            name = re.escape(version.removeprefix("v"))
            text = re.sub(rf"(?<![\w.])v?{name}(?!\w|\.\d)", " ", text)
        text = _DAY_MONTH_YEAR.sub(r" \1 \2 \3 ", text)
        return _NUMBER.findall(_LIST_NUMBER.sub(" ", text))

    @staticmethod
    def _readings(number: str) -> set[Decimal]:
        """What a written number can mean: 1.234 is a thousand to one reader and a fraction to another. None for
        something like 3.11.2, which is only compared as it is written."""
        plain = _THOUSANDS.sub("", number)
        readings = {Decimal(re.sub(r"[.,]", "", plain))} if _GROUPED.fullmatch(plain) else set()
        marks = re.findall(r"[.,]", plain)
        if not marks:
            readings.add(Decimal(plain))
        elif marks.count(marks[-1]) == 1:
            whole, _, fraction = plain.rpartition(marks[-1])
            readings.add(Decimal(f"{re.sub(r'[.,]', '', whole)}.{fraction}"))
        return readings
