from enum import StrEnum


class JiraTicketPart(StrEnum):
    """What `JiraTicketDetails` holds only when it was asked for, since each part is long or costs a request."""

    COMMENTS = "comments"
    RELATED = "related"
    HISTORY = "history"
