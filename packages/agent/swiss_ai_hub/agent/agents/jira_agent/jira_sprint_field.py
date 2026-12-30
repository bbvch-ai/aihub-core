from collections import Counter
from collections.abc import Sequence
from typing import Annotated, ClassVar, Self, override

from pydantic import Field
from swiss_ai_hub.core.jira import JiraSprint, JiraTicketOverview

from swiss_ai_hub.agent.agents.jira_agent.jira_extra_field import JiraExtraField
from swiss_ai_hub.agent.agents.jira_agent.jira_sprint_selection import JiraSprintSelection

_ORDER = ("active", "future", "closed")


class JiraSprintField(JiraExtraField):
    """The sprints of tickets, told apart by their id. With a selection only the sprints a condition asks for count, and
    `also_elsewhere` says that there are others."""

    STATES: ClassVar[dict[str, str]] = {"active": "running", "future": "future", "closed": "closed"}

    selection: Annotated[JiraSprintSelection | None, Field(description="None for every sprint of a ticket.")] = None

    def narrowed_by(
        self,
        condition: Annotated[str, "The condition that selects the tickets"],
        profile_filter: Annotated[str, "The profile's fixed filter"],
    ) -> Self:
        """Each on its own, as a ticket must match both."""
        found = JiraSprintSelection.of(condition, self) or JiraSprintSelection.of(profile_filter, self)
        return self.model_copy(update={"selection": found})

    @property
    @override
    def plural(self) -> str:
        return "sprints"

    @property
    @override
    def missing(self) -> str:
        return "a sprint"

    def is_readable(self, ticket: Annotated[JiraTicketOverview, "A ticket with its sprints loaded"]) -> bool:
        return ticket.is_readable(self.fields[0])

    def sprints_of(self, ticket: Annotated[JiraTicketOverview, "A ticket with its sprints loaded"]) -> list[JiraSprint]:
        """Those that count, each once. Where Jira found a ticket by a name and none of its sprints seems to be called
        so, it matched the name in a way of its own: all are shown then, as "without a sprint" would be wrong."""
        every = list({sprint.id: sprint for sprint in self.value_in(ticket, self.fields[0])}.values())
        if self.selection is None:
            return every
        held = [sprint for sprint in every if self.selection.holds(sprint)]
        return held or (every if self.selection.texts else [])

    def among(self, tickets: Annotated[Sequence[JiraTicketOverview], "The tickets"]) -> list[JiraSprint]:
        """Every sprint of the tickets that counts: running, future, then closed ones, newest first. A ticket whose
        sprints cannot be read is left aside here, as this also serves lines that only describe a sprint."""
        found = {
            sprint.id: sprint for ticket in tickets if self.is_readable(ticket) for sprint in self.sprints_of(ticket)
        }
        return sorted(found.values(), key=self._place)

    def labels(self, sprints: Annotated[Sequence[JiraSprint], "The sprints of a result"]) -> dict[int, str]:
        """By id `Sprint 12 (running)`; two teams can each have a sprint 12, then `Sprint 12 (id 72, running)`."""
        names = {sprint.id: " ".join(sprint.name.split()) for sprint in sprints}
        times = Counter(name.casefold() for name in names.values())
        ids = {
            sprint_id: f"id {sprint_id}, " if times[name.casefold()] > 1 else "" for sprint_id, name in names.items()
        }
        return {sprint.id: f"{names[sprint.id]} ({ids[sprint.id]}{self.STATES[sprint.state]})" for sprint in sprints}

    @override
    def values_of(self, tickets: Annotated[Sequence[JiraTicketOverview], "The tickets"]) -> list[list[str]]:
        found = [self.sprints_of(ticket) for ticket in tickets]
        labels = self.labels(list({sprint.id: sprint for sprints in found for sprint in sprints}.values()))
        return [[labels[sprint.id] for sprint in sprints] for sprints in found]

    def order(self, tickets: Annotated[Sequence[JiraTicketOverview], "The tickets"]) -> list[str]:
        """The values in the order of time, whatever their numbers."""
        sprints = self.among(tickets)
        labels = self.labels(sprints)
        return [labels[sprint.id] for sprint in sprints]

    def also_elsewhere(self, tickets: Annotated[Sequence[JiraTicketOverview], "The tickets"]) -> str | None:
        """`1 of these tickets was also in an earlier sprint.`"""
        if self.selection is None:
            return None
        everything = self.model_copy(update={"selection": None})
        others = [
            [sprint for sprint in everything.sprints_of(ticket) if not self.selection.holds(sprint)]
            for ticket in tickets
        ]
        number = sum(bool(found) for found in others)
        if not number:
            return None
        closed = all(sprint.state == "closed" for found in others for sprint in found)
        return (
            f"{number} of these tickets {'was' if number == 1 else 'were'} also in "
            f"{'an earlier' if closed else 'another'} sprint."
        )

    @override
    def cell(self, ticket: Annotated[JiraTicketOverview, "The ticket of the row"]) -> str:
        """The running or next sprint, else the last one, and how many there are beside it."""
        if not self.is_readable(ticket):
            return self.UNREADABLE
        sprints = self.among([ticket])
        if not sprints:
            return "-"
        earlier = sum(sprint.state == "closed" for sprint in sprints[1:])
        other = len(sprints) - 1 - earlier
        beside = [*([f"{earlier} earlier"] if earlier else []), *([f"{other} other"] if other else [])]
        return ", ".join([self.labels(sprints)[sprints[0].id], *beside])

    @override
    def shown(self, ticket: Annotated[JiraTicketOverview, "A ticket with its sprints loaded"]) -> str:
        """All of them."""
        return (", ".join(self.order([ticket])) or "-") if self.is_readable(ticket) else self.UNREADABLE

    @property
    @override
    def _names_in_jql(self) -> set[str]:
        return super()._names_in_jql | {"sprint"}

    @override
    def _spellings(self, name: str) -> tuple[str, ...]:
        """Also without the state and the id."""
        return (name, name.rsplit(" (", 1)[0])

    @staticmethod
    def _place(sprint: JiraSprint) -> tuple[int, float, int]:
        closed = sprint.state == "closed"
        moment = (sprint.completed or sprint.end or sprint.start) if closed else sprint.start
        direction = -1 if closed else 1
        time = direction * moment.timestamp() if moment else float("inf")
        return _ORDER.index(sprint.state), time, direction * sprint.id
