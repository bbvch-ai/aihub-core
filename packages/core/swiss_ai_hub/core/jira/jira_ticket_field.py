from enum import StrEnum


class JiraTicketField(StrEnum):
    """A field a search can load for a `JiraTicketOverview`; the value is Jira's own id of it, on both editions."""

    SUMMARY = "summary"
    DESCRIPTION = "description"
    ISSUE_TYPE = "issuetype"
    STATUS = "status"
    PRIORITY = "priority"
    RESOLUTION = "resolution"
    ASSIGNEE = "assignee"
    REPORTER = "reporter"
    LABELS = "labels"
    COMPONENTS = "components"
    FIX_VERSIONS = "fixVersions"
    CREATED = "created"
    UPDATED = "updated"
    RESOLVED = "resolutiondate"
    DUE = "duedate"

    @property
    def has_history(self) -> bool:
        """Jira sets these three times itself and never records them as a change."""
        return self not in (JiraTicketField.CREATED, JiraTicketField.UPDATED, JiraTicketField.RESOLVED)
