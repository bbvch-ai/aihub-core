"""The values Jira has, whether or not a ticket has them."""

import pytest
from pydantic import ValidationError

from swiss_ai_hub.agent.agents.jira_agent.jira_field_name import JiraFieldName
from swiss_ai_hub.agent.agents.jira_agent.jira_known_values import JiraKnownValues
from swiss_ai_hub.agent.agents.jira_agent.tests.jira_tickets import JiraTickets as T

KNOWN = JiraKnownValues(
    issue_types={"ENG": ["Bug", "Task"], "SD": ["Task", "Incident"]}, versions=["1.0", "1.0"], statuses=T.STATUSES
)


def test_the_values_jira_lists():
    assert KNOWN.names(JiraFieldName.TYPE) == ["Bug", "Task", "Incident"]
    assert KNOWN.names(JiraFieldName.FIX_VERSION) == ["1.0"]
    assert KNOWN.names(JiraFieldName.OPEN_OR_DONE) == ["open", "done"]
    assert KNOWN.names(JiraFieldName.PRIORITY) == []


def test_no_list_can_be_forgotten():
    with pytest.raises(ValidationError, match="3 validation errors"):
        JiraKnownValues()
