from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource


class JqlReading(BaseModel):
    """The query model's reading of a request: the JQL condition that selects its tickets, and who wrote it."""

    condition: Annotated[
        str,
        Field(
            description="The JQL condition, without the project restriction and without ORDER BY. Empty selects "
            "every ticket the assistant may read."
        ),
    ]
    source: Annotated[
        JqlSource,
        Field(
            description='"user" when the condition is JQL copied exactly from the user\'s message, "generated" when '
            "it was written from the request."
        ),
    ]
