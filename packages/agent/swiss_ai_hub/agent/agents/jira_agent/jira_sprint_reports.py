import re
from typing import Annotated

_WORDS = re.compile(
    r"""velocity | velocities | v[ée]locit[éeà] | velozität
    | burn[\s-]?down
    | commitment | \bcommitt?ed\b | \bcommitt?e(?:n|t|te|ten)?\b
    | \bcommit(?:s|ting)?\s+(?:(?:it|them|our|your)sel(?:f|ves)\s+)?to\b
    | \b(?:sprint|team)geschwindigkeit
    | \bzu(?:ge|zu)?sag | \bsag(?:en|t|te|ten)\b[^.?!]*\bzu\s*(?:[.?!,]|$)
    | \bverpflicht(?:en|et|ete|eten|ung|ungen)\b
    | \bengag(?:é|ées?\b|ees?\b) | (?:\b[mst]'(?:y\s)?|\b(?:nous|vous)\s)engag(?!ement)
    | (?:l'|d'|\b(?:un|notre|votre|leur|cet|les|nos|vos|des)\s)engagements?\b
    | \bimpegn(?!ativ)""",
    re.IGNORECASE | re.VERBOSE,
)


class JiraSprintReports:
    """Notices a question for a velocity, a burndown or what a sprint had committed to. Tickets only show how things
    stand today, and a model told not to work such a figure out did it anyway."""

    @staticmethod
    def are_asked_for(message: Annotated[str, "What the user wrote"]) -> bool:
        """By words alone, as what is then said holds for every question. "Commit" is mostly one of the code."""
        return bool(_WORDS.search(message.replace("’", "'")))
