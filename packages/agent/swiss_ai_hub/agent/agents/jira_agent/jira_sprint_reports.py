import re
from typing import Annotated

_WORDS = re.compile(
    r"""velocity | velocities | v[ée]locit[éeà] | velozität
    | burn[\s-]?down
    | commitment | \bcommitt?ed\b | \bcommitt?et\b
    | \b(?:sprint|team)geschwindigkeit
    | \bzugesagt | \bzusagen?\b
    | \bengag[ée]e?s?\b | (?:l'|d'|\b(?:un|notre|votre|leur|cet|les|nos|vos|des)\s)engagements?\b
    | \bimpegn(?:o|i|at[oaie])\b""",
    re.IGNORECASE | re.VERBOSE,
)


class JiraSprintReports:
    """Notices a question for a velocity, a burndown or what a sprint had committed to. Tickets only show how things
    stand today, and a model told not to work such a figure out did it anyway."""

    @staticmethod
    def are_asked_for(message: Annotated[str, "What the user wrote"]) -> bool:
        """By words alone, as what is then said holds for every question. "Commit" is mostly one of the code."""
        return bool(_WORDS.search(message.replace("’", "'")))
