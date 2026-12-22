from enum import StrEnum


class TicketBudgetOutcome(StrEnum):
    """Whether the selected tickets fit the answer model's input, and if not, what the user or the admin can change."""

    FITS = "fits"
    OVER_BUDGET = "over_budget"
    OVERSIZED_TICKET = "oversized_ticket"
    MISCONFIGURED = "misconfigured"
