from enum import StrEnum


class StaanMarket(StrEnum):
    """The markets Staan ranks results for that the platform's languages map to. Staan has no Italian market, and
    answers for `fr-fr` when none is sent, whatever the query's language."""

    DE_DE = "de-de"
    EN_GB = "en-gb"
    FR_FR = "fr-fr"
