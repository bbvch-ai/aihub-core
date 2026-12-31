from swiss_ai_hub.core.jira.jira_error import JiraError


class JiraPictureError(JiraError):
    """A picture that is not read: not shown in the ticket, of another kind, too large or at another address. The
    ticket itself was read, so the answer can still be given without it."""
