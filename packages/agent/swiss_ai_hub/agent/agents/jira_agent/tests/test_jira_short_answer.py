"""The output limit of a query and of a yes or no: room for thinking, within what the model allows."""

from types import SimpleNamespace

import pytest

from swiss_ai_hub.agent.agents.jira_agent.jira_short_answer import JiraShortAnswer


@pytest.mark.parametrize(("model_limit", "limit"), [(32768, 8192), (8192, 8192), (4096, 4096), (None, 8192)])
def test_never_more_than_the_model_allows(model_limit: int | None, limit: int):
    llm = SimpleNamespace(max_tokens=model_limit)

    JiraShortAnswer.limit(llm)

    assert llm.max_tokens == limit
