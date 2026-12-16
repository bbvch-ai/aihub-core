from enum import StrEnum
from typing import Self


class StaanMarket(StrEnum):
    """The markets Staan ranks results for that the platform's languages map to. Staan answers for `fr-fr` when none
    is sent, whatever the query's language."""

    DE_DE = "de-de"
    EN_GB = "en-gb"
    FR_FR = "fr-fr"

    @classmethod
    def for_language(cls, language: str) -> Self | None:
        """The market for a language code such as `de` or `de-CH`, or None for any other. Staan has no Italian market;
        `en-gb` brought Swiss sources for Italian queries, where its default `fr-fr` brought French ones."""
        return {"de": cls.DE_DE, "en": cls.EN_GB, "fr": cls.FR_FR, "it": cls.EN_GB}.get(language.split("-")[0].lower())
