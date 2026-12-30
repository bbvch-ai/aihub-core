from swiss_ai_hub.core.jira.jira_error import JiraError


class JiraMalformedAnswerError(JiraError):
    """Jira answered, but not in the shape its REST API promises: HTML instead of JSON, a validation answer that does
    not match the queries sent, or a ticket from a project the search was not scoped to.

    Read as an answer, any of these could pass for a valid query or an empty result, so the read stops instead.
    """
