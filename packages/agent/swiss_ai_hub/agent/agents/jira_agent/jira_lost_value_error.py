from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_refused_value import JiraRefusedValue


class JiraLostValueError(ValueError):
    """The query model left out a value that Jira had refused. The call ends, as its number would be over other tickets
    than asked for."""

    def __init__(self, refused: Annotated[JiraRefusedValue, "What Jira refused"]) -> None:
        super().__init__(f"The condition lost {refused.clause.field} {refused.value!r}, which Jira had refused.")
        self.refused = refused
