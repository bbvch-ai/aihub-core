from enum import StrEnum


class ScheduleStatus(StrEnum):
    """Whether a schedule can fire right now, judged from its target, its stored cron and, for a personal one,
    whether its last due run was blocked because its owner lost access."""

    OK = "ok"
    PAUSED = "paused"
    AGENT_OFFLINE = "agent_offline"
    AGENT_NOT_SCHEDULABLE = "agent_not_schedulable"
    PROFILE_MISSING = "profile_missing"
    OVER_LIMIT = "over_limit"
    INVALID_SCHEDULE = "invalid_schedule"
    BLOCKED = "blocked"

    @property
    def fires(self) -> bool:
        """Whether runs are still coming: an offline agent's runs resume once it is back, every other state skips."""
        return self in (ScheduleStatus.OK, ScheduleStatus.AGENT_OFFLINE)
