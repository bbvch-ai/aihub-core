from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraStatus

from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName


class JiraKnownValues(BaseModel):
    """The values Jira has, whether or not a ticket has them: only for these is "0 tickets" a true answer rather
    than a misspelt name."""

    MOST_NAMED: ClassVar[int] = 10

    model_config = ConfigDict(frozen=True)

    issue_types: Annotated[dict[str, list[str]], Field(description="The issue types by project key.")]
    versions: Annotated[list[str], Field(description="The versions of the permitted projects.")]
    statuses: Annotated[list[JiraStatus], Field(description="Jira's status list; one name can occur twice.")]

    def names(self, field: Annotated[JiraFieldName, "The field"]) -> list[str]:
        """Empty for a field whose values nobody lists."""
        match field:
            case JiraFieldName.TYPE:
                return list(dict.fromkeys(name for names in self.issue_types.values() for name in names))
            case JiraFieldName.FIX_VERSION:
                return list(dict.fromkeys(self.versions))
            case JiraFieldName.STATUS:
                return list(dict.fromkeys(status.name for status in self.statuses))
            case JiraFieldName.OPEN_OR_DONE:
                return ["open", "done"]
            case _:
                return []
