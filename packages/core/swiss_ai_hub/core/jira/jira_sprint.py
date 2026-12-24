import re
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.core.jira.jira_timestamp import JiraTimestamp

_KEYS = (
    "activatedDate|autoStartStop|completeDate|endDate|goal|id|incompleteIssuesDestinationId|name|rapidViewId|sequence"
    "|startDate|state|synced"
)
_KEY = re.compile(rf"(?:^|,)({_KEYS})=")
_FREE_TEXT = ("goal", "name")
_ABSENT = "<null>"


class JiraSprint(BaseModel):
    """One sprint as Jira describes it on a ticket, which needs no request to a board. Two sprints can share a name;
    the id tells them apart."""

    MOST_PARTS_OF_A_TEXT: ClassVar[int] = 100

    model_config = ConfigDict(frozen=True)

    id: Annotated[int, Field(description="Jira's id of the sprint, which `sprint = 72` finds.")]
    name: Annotated[str, Field(description="The name a team gave it.")]
    state: Annotated[Literal["active", "future", "closed"], Field(description="Active is the running one.")]
    start: Annotated[datetime | None, Field(description="Planned start; a future sprint may have none.")] = None
    end: Annotated[datetime | None, Field(description="Planned end.")] = None
    completed: Annotated[datetime | None, Field(description="When it was closed.")] = None
    goal: Annotated[str, Field(description="What the team wants to reach; empty without a goal.")] = ""

    @classmethod
    def from_answer(
        cls,
        answer: Annotated[dict[str, Any] | str, "An object on Cloud, a text on Data Center"],
        zone: Annotated[ZoneInfo, "The time zone of the account's Jira profile"],
    ) -> Self:
        """`ValueError` or `KeyError` when the answer is not a sprint."""
        found = cls._parts_of(answer) if isinstance(answer, str) else answer
        return cls(
            id=found["id"],
            name=found["name"],
            state=found["state"].lower(),
            goal=found.get("goal") or "",
            **{
                name: JiraTimestamp.in_zone(found[key], zone)
                for name, key in (("start", "startDate"), ("end", "endDate"), ("completed", "completeDate"))
                if found.get(key)
            },
        )

    @classmethod
    def _parts_of(cls, text: str) -> dict[str, str]:
        """The keys and values of ``…Sprint@1a2b[id=7,state=ACTIVE,name=…,goal=<null>,…]``.

        Jira escapes nothing, so a name or a goal may hold commas, brackets and even ``,id=99``. Jira writes each key
        once, in an order that differs between versions. A key not known here, as a newer Jira may add, sticks to the
        value before it. No value but a name or a goal holds a comma, so there it is cut off; right after a name or a
        goal it cannot be told from their text and stays in it, unless there is no goal at all.
        """
        inside = text[text.find("[") + 1 : text.rfind("]")]
        pieces = _KEY.split(inside)[1:]
        parts = list(zip(pieces[::2], pieces[1::2], strict=True))
        found = cls._assigned(parts, {}, None) if len(parts) <= cls.MOST_PARTS_OF_A_TEXT else None
        if found is None:
            raise ValueError("The text of a sprint cannot be told apart into its keys.")
        cut = {key: value if key in _FREE_TEXT else value.split(",", 1)[0] for key, value in found.items()}
        return {key: value for key, value in cut.items() if value.split(",", 1)[0] != _ABSENT}

    @classmethod
    def _assigned(
        cls, parts: list[tuple[str, str]], found: dict[str, str], current: str | None
    ) -> dict[str, str] | None:
        """A part starts its key or belongs to the name or goal it stands in. Of all ways to place every part, the one
        that finds most keys is right, and of two such ways the one that starts a key earlier; None if there is none."""
        if not parts:
            return found
        (key, value), rest = parts[0], parts[1:]
        ways = []
        if key not in found:
            ways.append(cls._assigned(rest, {**found, key: value}, key))
        if current in _FREE_TEXT:
            ways.append(cls._assigned(rest, {**found, current: f"{found[current]},{key}={value}"}, current))
        return max((way for way in ways if way is not None), key=len, default=None)
