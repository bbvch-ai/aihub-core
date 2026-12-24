from enum import StrEnum


class JiraAnswerMode(StrEnum):
    """How the agent gets to its answer."""

    ALL_TICKETS = "all_tickets"
    STEP_BY_STEP = "step_by_step"
