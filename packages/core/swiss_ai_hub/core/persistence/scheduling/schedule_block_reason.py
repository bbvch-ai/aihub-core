from enum import StrEnum


class ScheduleBlockReason(StrEnum):
    """Why a personal schedule's run was not started: its owner no longer may do what the schedule does.

    Checked again at every due occurrence, so a schedule whose owner gets the access back runs again on its own.
    """

    OWNER_DELETED = "owner_deleted"
    OWNER_LEFT_TENANT = "owner_left_tenant"
    OWNER_DISABLED = "owner_disabled"
    OWNER_LOST_SCHEDULE_ACCESS = "owner_lost_schedule_access"
    OWNER_LOST_AGENT_ACCESS = "owner_lost_agent_access"
