from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError


class JiraNobodyMatchedError(JiraCallRefusedError):
    """A call for the tickets of somebody whose name nobody has in the selection."""
