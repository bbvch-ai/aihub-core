from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.events.base_event import BaseEvent


class ReplayedRuns(BaseModel):
    """What a startup replay learned about each run it brought back, to keep only the runs still in progress."""

    seen: set[str] = Field(default_factory=set)
    started: dict[str, int] = Field(default_factory=dict)
    ended: set[str] = Field(default_factory=set)

    def observe(
        self,
        execution_context_id: Annotated[str, "Run the replayed event belongs to"],
        event: Annotated[BaseEvent, "Replayed event, carrying its stream sequence"],
    ) -> None:
        self.seen.add(execution_context_id)
        if event.is_start_event or event.is_process_start_event:
            self.started.setdefault(execution_context_id, event._jetstream_sequence)
        if (
            event.is_stop_event
            or event.is_exception_event
            or event.is_process_stop_event
            or event.is_process_exception_event
        ):
            self.ended.add(execution_context_id)

    def finished(self, in_progress: Annotated[set[str], "Runs known to be in progress"]) -> set[str]:
        """
        Replayed runs that are over: those that ended within the replay, and those neither known to be in
        progress nor started within it, which began before the replay's start and therefore ended long ago.
        """
        return self.ended | {
            execution_context_id
            for execution_context_id in self.seen
            if execution_context_id not in in_progress and execution_context_id not in self.started
        }

    def started_unrecorded(self, recorded: Annotated[set[str], "Runs the registry already holds"]) -> dict[str, int]:
        """
        Runs that started within the replay, have not ended, and are missing from the registry: their start event
        was published while no process was there to record it.
        """
        return {
            execution_context_id: sequence
            for execution_context_id, sequence in self.started.items()
            if execution_context_id not in self.ended and execution_context_id not in recorded
        }
