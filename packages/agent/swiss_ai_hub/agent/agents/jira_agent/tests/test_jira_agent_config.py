from typing import Any

import pytest
from pydantic import ValidationError
from swiss_ai_hub.core.form import Checkbox, ConfigSpecs
from swiss_ai_hub.core.form.form import Form

from swiss_ai_hub.agent.agents.jira_agent import JiraAgent, JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_agent import with_tool_loop_mode, without_tool_loop_mode
from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import (
    DEFAULT_QUERY_INSTRUCTIONS,
    DEFAULT_RESPONSE_INSTRUCTIONS,
)
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_loop_config import JiraToolLoopConfig
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop

_FORM = JiraAgentConfig.as_form()
_PUBLISHED = ToolLoop.published_config(_FORM, JiraAgent)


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


@pytest.mark.asyncio
@pytest.mark.parametrize("saved", [{}, {"use_tool_loop": False}, {"use_tool_loop": True}])
async def test_only_the_ticked_box_starts_the_tool_loop(saved: dict[str, bool]):
    """A profile saved before the checkbox existed has no value and keeps its flow."""
    config, ticked = _stored(**saved), bool(saved.get("use_tool_loop"))

    assert await with_tool_loop_mode(config) is ticked
    assert await without_tool_loop_mode(config) is not ticked


def test_the_form_has_one_checkbox_for_the_tool_loop_and_no_settings_of_it():
    elements = {element.name: element for element in _PUBLISHED.to_formkit_form()}

    assert isinstance(_PUBLISHED.use_tool_loop, Checkbox)
    assert elements["use_tool_loop"].value is False
    assert elements["additional_fields"].condition_if == f"$get({elements['use_tool_loop'].ref}).value"
    assert "tool_loop" not in elements
    assert "tool_loop" not in ConfigSpecs.from_form(_PUBLISHED, JiraAgentConfig.__name__).config_schema["properties"]


@pytest.mark.parametrize(
    "saved",
    [
        {"max_iterations": 50, "max_tool_calls": 100, "max_result_tokens": 1},
        {"disable_tools": True, "disabled_tools": ["count_tickets"]},
        {"approvals": [{"tool": "count_tickets", "policy": "ask"}]},
        {"max_iterations": "not a number"},
        None,
    ],
)
def test_a_saved_tool_loop_never_changes_its_limits(saved: dict[str, Any] | None):
    limits = _stored(use_tool_loop=True, tool_loop=saved).tool_loop

    assert limits == JiraToolLoopConfig()
    assert (limits.max_iterations, limits.max_tool_calls, limits.max_result_tokens) == (10, 20, 16_000)
    assert limits.disabled_tools in (None, [])
    assert not limits.approvals


def test_the_limits_default_to_the_decided_values():
    config = _stored()

    assert (config.max_tickets, config.max_answer_tokens, config.max_query_attempts) == (300, 65536, 3)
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


def test_additional_fields_are_a_list_of_names_and_none_by_default():
    [element] = [element for element in _FORM.to_formkit_form() if element.name == "additional_fields"]

    assert not element.required
    assert _stored().additional_field_names() == []
    assert _stored(additional_fields="").additional_field_names() == []
    assert _stored(additional_fields=["Effort", " Team ", "", "Effort"]).additional_field_names() == ["Effort", "Team"]
