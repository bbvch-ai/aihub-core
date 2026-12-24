from collections.abc import Sequence
from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.events.agent import RefusalReason, ToolResultEvent

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraSide
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_shown_part import JiraShownPart
from swiss_ai_hub.agent.context.run.run_context import RunContext

_OF_JIRA = (
    RefusalReason.SOURCE_UNAVAILABLE,
    RefusalReason.SOURCE_ANSWER_MALFORMED,
    RefusalReason.ACCESS_DENIED,
    RefusalReason.INVALID_CONFIGURATION,
)


class JiraToolOutcomes(BaseModel):
    """What the tool calls of a run came to. From this code decides whether the turn is an answer or a refusal, and
    what the user must know beside it."""

    KEY: ClassVar[str] = "jira_agent:calls"
    SELECTING: ClassVar[tuple[str, ...]] = ("find_tickets", "count_tickets")
    REASONS: ClassVar[tuple[RefusalReason, ...]] = (
        *_OF_JIRA,
        RefusalReason.TOO_MANY_RESULTS,
        RefusalReason.OUT_OF_SCOPE,
        RefusalReason.NO_MATCHES,
        RefusalReason.UNKNOWN_VALUE,
        RefusalReason.INVALID_QUERY,
    )
    """The first one that a call ended with is why the turn has no answer."""

    model_config = ConfigDict(frozen=True)

    records: Annotated[list[JiraCallRecord], Field(description="One for each call, in the order they ended.")] = []

    @classmethod
    async def add(
        cls,
        record: Annotated[JiraCallRecord, "What a call came to"],
        run_context: Annotated[RunContext, "The run's context"],
    ) -> None:
        """In one step, since calls of one round run side by side."""
        stored = record.model_dump(mode="json")
        await run_context.update(cls.KEY, lambda records: [*records, stored], [])

    @classmethod
    async def load(
        cls,
        run_context: Annotated[RunContext, "The run's context"],
        results: Annotated[Sequence[ToolResultEvent], "Every tool result of the run"] = (),
    ) -> Self:
        """A call the loop itself refused, for wrong arguments or an unknown tool, left no record."""
        kept = [JiraCallRecord.model_validate(record) for record in await run_context.get(cls.KEY, [])]
        without_record = [
            JiraCallRecord(failure=RefusalReason.INVALID_QUERY, selects=result.name in cls.SELECTING)
            for result in results
            if result.is_error
        ]
        return cls(records=[*kept, *without_record])

    @property
    def found(self) -> bool:
        return any(record.found for record in self.records)

    @property
    def failure(self) -> JiraCallRecord | None:
        """The call that decides why there is no answer; None when a call found something, or without any call. Of calls
        with the same reason, one whose sentence the user must read in any case, then one that has a sentence."""
        if self.found:
            return None
        failed = [record for record in self._standing if record.failure]
        return min(
            failed,
            key=lambda record: (self._rank(record.failure), not record.always_said, not record.sentence),
            default=None,
        )

    @property
    def jira_failure(self) -> JiraCallRecord | None:
        return next((record for record in self._standing if record.failure in _OF_JIRA), None)

    @property
    def _standing(self) -> list[JiraCallRecord]:
        """Without a lookup that failed for a technical reason and worked when the same call was made again."""
        return [
            record
            for index, record in enumerate(self.records)
            if record.failure not in _OF_JIRA
            or not any(
                later.asked and later.asked == record.asked and later.failure not in _OF_JIRA
                for later in self.records[index + 1 :]
            )
        ]

    @property
    def was_too_large(self) -> bool:
        return any(record.failure is RefusalReason.TOO_MANY_RESULTS for record in self.records)

    @property
    def in_comments(self) -> bool:
        return any(record.in_comments for record in self.records)

    @property
    def counted_in_groups(self) -> bool:
        return any(record.counted_in_groups for record in self.records)

    @property
    def notes(self) -> list[JiraQueryNote]:
        kept: list[JiraQueryNote] = []
        for note in (note for record in self.records for note in record.notes):
            kept += [note] if note not in kept else []
        return kept

    @property
    def told(self) -> list[str]:
        return list(dict.fromkeys(sentence for record in self.records for sentence in record.told))

    @property
    def selected_tickets(self) -> bool:
        """Whether any call was to find or count tickets, whatever came of it."""
        return any(record.selects for record in self.records)

    @property
    def unseen(self) -> list[JiraSide]:
        """The sides asked for that the profile hides, each once."""
        return list(dict.fromkeys(record.unseen for record in self.records if record.unseen))

    @property
    def names_nobody_has(self) -> list[JiraNameSearch]:
        """Each once. Only after the last call is it known that no other one found the person."""
        searches = [search for record in self.records for search in record.names]
        kept: list[JiraNameSearch] = []
        for search in searches:
            said = any(search.repeats(other) for other in kept)
            if not search.found and not said and not any(other.finds(search) for other in searches):
                kept.append(search)
        return kept

    @property
    def typed(self) -> set[str]:
        return {record.typed for record in self.records if record.typed}

    @property
    def not_read(self) -> list[str]:
        """Tickets of which no call showed anything it was asked for."""
        missing = self._missing
        return self._in_order({part.key for part in missing} - self._partly_shown)

    @property
    def not_shown_in_full(self) -> list[str]:
        return self._in_order({part.key for part in self._missing} & self._partly_shown)

    @property
    def _shown(self) -> list[JiraShownPart]:
        return [part for record in self.records for part in record.parts]

    @property
    def _missing(self) -> list[JiraShownPart]:
        """Parts no call showed in full, a later call included."""
        whole = {(part.key, part.part) for part in self._shown if part.shown == "all"}
        return [part for part in self._shown if (part.key, part.part) not in whole]

    @property
    def _partly_shown(self) -> set[str]:
        return {part.key for part in self._shown if part.shown != "nothing"}

    @staticmethod
    def _in_order(keys: set[str]) -> list[str]:
        return sorted(keys, key=lambda key: (key.rpartition("-")[0], int(key.rpartition("-")[2])))

    @classmethod
    def _rank(cls, reason: RefusalReason | None) -> int:
        return cls.REASONS.index(reason) if reason in cls.REASONS else len(cls.REASONS)
