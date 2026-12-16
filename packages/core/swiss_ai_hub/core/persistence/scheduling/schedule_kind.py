from enum import StrEnum


class ScheduleKind(StrEnum):
    """Who a schedule belongs to. An enum rather than a flag so personal schedules (#2656) need no migration."""

    SYSTEM = "system"
