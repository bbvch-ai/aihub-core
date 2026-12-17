from typing import Any

import pytest
from pydantic import ValidationError
from swiss_ai_hub.core.form import ConfigSpecs
from swiss_ai_hub.core.form.form import Form

from swiss_ai_hub.agent.agents.jira_agent import JiraAgent, JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import (
    DEFAULT_QUERY_INSTRUCTIONS,
    DEFAULT_RESPONSE_INSTRUCTIONS,
)

_FORM = JiraAgentConfig.as_form()


def _stored(**fields: Any) -> JiraAgentConfig:
    """A profile as the dispatcher builds it: the deployment-fixed values merged with what the admin saved."""
    submitted = {
        "agent_id": "jira",
        "name": {"en": "Jira"},
        "description": {"en": "Reads Jira."},
        "icon": "mage:robot",
        "llm": {"model_name": "text-generation/gemma-4-31B-it"},
        "jira": {
            "base_url": "https://acme.atlassian.net",
            "deployment": "cloud",
            "email": "a@acme.ch",
            "api_token": "t",
        },
        **fields,
    }
    return JiraAgentConfig.model_validate(Form.deep_merge(_FORM.get_non_configurable_values(), submitted))


def test_the_blueprint_passes_its_own_workflow_validation():
    JiraAgent.validate_workflow(JiraAgentConfig)


def test_it_answers_structured_requests_and_ends_refusals_as_refusals():
    assert JiraAgent.supports_response_schema()
    assert "RefusalStopEvent" in {stop.__name__ for stop in JiraAgent.get_stop_events()}


def test_the_admin_configures_the_connection_projects_filter_and_instructions_but_not_the_limits():
    configurable = set(ConfigSpecs.from_form(_FORM, JiraAgentConfig.__name__).config_schema["properties"])

    assert {"jira", "project_keys", "mandatory_filter", "query_instructions", "response_instructions"} <= configurable
    assert not {"max_tickets", "max_answer_tokens", "max_query_attempts"} & configurable


def test_the_limits_default_to_the_decided_values():
    config = _stored()

    assert (config.max_tickets, config.max_answer_tokens, config.max_query_attempts) == (300, 16384, 3)
    assert config.number_of_input_tokens is None
    assert config.capped_jira().max_tickets == 300
    assert config.jira.max_tickets == 1000


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_tickets", 1001),
        ("max_tickets", 0),
        ("max_answer_tokens", 511),
        ("max_answer_tokens", 65537),
        ("max_query_attempts", 0),
        ("max_query_attempts", 6),
    ],
)
def test_a_direct_save_cannot_lift_the_limits_past_their_bounds(field: str, value: int):
    with pytest.raises(ValidationError, match=field):
        _stored(**{field: value})


def test_the_instructions_are_pre_filled_and_required():
    elements = {element.name: element for element in _FORM.to_formkit_form()}

    for field, default in (
        ("query_instructions", DEFAULT_QUERY_INSTRUCTIONS),
        ("response_instructions", DEFAULT_RESPONSE_INSTRUCTIONS),
    ):
        assert elements[field].required
        assert elements[field].value == default
    assert not elements["mandatory_filter"].required


@pytest.mark.parametrize("blank", ["", "   ", "\n\t "])
@pytest.mark.parametrize("field", ["query_instructions", "response_instructions"])
def test_blank_instructions_are_refused(field: str, blank: str):
    with pytest.raises(ValidationError, match=field):
        _stored(**{field: blank})


def test_instructions_are_kept_without_their_surrounding_whitespace():
    assert _stored(query_instructions="  Use fixVersion.\n").query_instructions == "Use fixVersion."


def test_a_profile_whose_last_project_was_removed_has_none():
    assert _stored(project_keys="").projects() == []
    assert _stored(project_keys=["ALPHA", "BETA"]).projects() == ["ALPHA", "BETA"]


def test_only_the_jira_token_is_a_secret():
    assert set(_FORM.secret_field_paths()) == {"jira.api_token"}
