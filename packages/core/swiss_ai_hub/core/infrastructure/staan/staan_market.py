from enum import StrEnum
from typing import Self


class StaanMarket(StrEnum):
    """The markets Staan ranks results for that the platform's languages map to. Staan has no Italian market, and
    answers for `fr-fr` when none is sent, whatever the query's language."""

    DE_DE = "de-de"
    EN_GB = "en-gb"
    FR_FR = "fr-fr"

    @classmethod
    def for_language(cls, language: str) -> Self | None:
        """The market for a language code such as `de` or `de-CH`, or None where Staan has none (Italian)."""
        return {"de": cls.DE_DE, "en": cls.EN_GB, "fr": cls.FR_FR}.get(language.split("-")[0].lower())
