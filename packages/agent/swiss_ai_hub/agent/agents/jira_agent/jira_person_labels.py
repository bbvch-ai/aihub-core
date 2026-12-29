from collections import Counter
from collections.abc import Iterable
from typing import Annotated

from swiss_ai_hub.core.jira import JiraPerson


class JiraPersonLabels:
    """What people are called in a result. Two people can have one name, and their tickets must never be added up."""

    NAMELESS = "unknown"

    @classmethod
    def of(cls, people: Annotated[Iterable[JiraPerson], "Everyone the result names"]) -> dict[str, str]:
        """The display name by the person's id, with the account beside it where the name alone says too little."""
        names = {person.id: person.name or cls.NAMELESS for person in people}
        times = Counter(names.values())
        return {
            person_id: name if times[name] == 1 else f"{name} (account {person_id})"
            for person_id, name in names.items()
        }
