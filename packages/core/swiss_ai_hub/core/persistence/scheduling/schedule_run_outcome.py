from enum import StrEnum


class ScheduleRunOutcome(StrEnum):
    """Whether the scheduler managed to start a run, not whether the run finished (#2657 reports that)."""

    STARTED = "started"
    FAILED_TO_START = "failed_to_start"
    BLOCKED = "blocked"
