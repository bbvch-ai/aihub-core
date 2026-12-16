from enum import StrEnum


class ScheduleKind(StrEnum):
    """Who a schedule belongs to.

    A system schedule starts an agent built to run without a message and belongs to the tenant; a personal one sends
    its owner's message to a chat agent, in the owner's name (#2656).
    """

    SYSTEM = "system"
    PERSONAL = "personal"
