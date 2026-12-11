from enum import StrEnum


class ScheduleStatus(StrEnum):
    """Whether a schedule can fire right now, judged from its target and its stored cron."""

    OK = "ok"
    PAUSED = "paused"
    AGENT_OFFLINE = "agent_offline"
    AGENT_NOT_SCHEDULABLE = "agent_not_schedulable"
    INVALID_SCHEDULE = "invalid_schedule"
