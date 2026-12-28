"""Guards on the shipped Universal Agent profile templates.

A template is published through the blueprint's form, which keeps only the fields that form makes configurable and
offers the blueprint's own tool names as options. A setting outside either would be dropped silently or saved as a
profile the Admin UI cannot edit, so both are checked against the form the runner actually publishes.
"""

import pytest
from swiss_ai_hub.agent.capabilities import (
    EXTRACT_RECORDS_TOOL,
    SEARCH_KNOWLEDGE_TOOL,
    ToolApprovalPolicy,
    ToolLoop,
    WebFetchConfig,
    WebSearchConfig,
)
from swiss_ai_hub.core.i18n import LocaleString

from app.universal_agent.templates import get_all_templates
from swiss_ai_hub.ee.agents.universal_agent import UniversalAgent, UniversalAgentConfig

_LOCALES = ("de", "en", "fr", "it")

_TEMPLATES = get_all_templates()

_PUBLISHED_CONFIG = ToolLoop.published_config(UniversalAgentConfig.as_form().for_discovery(), UniversalAgent)


@pytest.fixture(params=_TEMPLATES, ids=lambda template: template.agent_id)
def template(request: pytest.FixtureRequest) -> UniversalAgentConfig:
    return request.param


def test_at_least_one_template_is_shipped():
    """An empty list renders no Templates group at all, leaving the blueprint with a blank form only."""
    assert _TEMPLATES


def test_template_data_validates_against_the_published_form(template: UniversalAgentConfig):
    template_data = template.to_template_data(_PUBLISHED_CONFIG).model_dump()

    _PUBLISHED_CONFIG.to_configurable_submission_model().model_validate(template_data)


def test_tool_settings_survive_publishing(template: UniversalAgentConfig):
    """`tool_loop` is configurable only once the runner publishes it, so a plain `as_form()` would drop it."""
    template_data = template.to_template_data(_PUBLISHED_CONFIG).model_dump()

    assert template_data["tool_loop"]["disabled_tools"] == template.tool_loop.disabled_tools
    assert template_data["knowledge_tool"]["every_readable_collection"] == (
        template.knowledge_tool.every_readable_collection
    )


def test_tool_settings_name_only_tools_the_blueprint_offers(template: UniversalAgentConfig):
    tool_names = set(UniversalAgent.tools.names())
    configured = {*template.tool_loop.disabled_tools, *(rule.tool for rule in template.tool_loop.approvals)}

    assert configured <= tool_names, configured - tool_names


def test_every_template_can_search_knowledge(template: UniversalAgentConfig):
    """Searching the organisation's documents is what sets this blueprint apart from a plain chat."""
    assert SEARCH_KNOWLEDGE_TOOL not in template.tool_loop.disabled_tools
    assert template.knowledge_tool.every_readable_collection or template.knowledge_tool.sources


def test_name_and_description_are_translated(template: UniversalAgentConfig):
    for field in (template.name, template.description):
        assert isinstance(field, LocaleString)
        for locale in _LOCALES:
            assert getattr(field, locale)


def test_instructions_are_translated_when_set(template: UniversalAgentConfig):
    if template.instructions is None:
        return
    assert isinstance(template.instructions, LocaleString)
    for locale in _LOCALES:
        assert getattr(template.instructions, locale)


def test_agent_ids_are_unique():
    agent_ids = [template.agent_id for template in _TEMPLATES]
    assert len(set(agent_ids)) == len(agent_ids)


def test_memory_model_is_enabled_on_gemma(template: UniversalAgentConfig):
    """A set `memory_llm` is what switches its toggle on; left unset the form opens it disabled."""
    template_data = template.to_template_data(_PUBLISHED_CONFIG).model_dump()

    assert template_data["user_memory"]["memory_llm"] == "text-generation/gemma-4-31B-it"


def test_kimi_answers_and_gemma_runs_the_task_steps(template: UniversalAgentConfig):
    template_data = template.to_template_data(_PUBLISHED_CONFIG).model_dump()

    assert template_data["llm"]["model_name"] == "text-generation/Kimi-K2.6"
    assert template_data["task_llm"]["model_name"] == "text-generation/gemma-4-31B-it"


def test_organization_memory_is_left_for_the_admin_to_enable(template: UniversalAgentConfig):
    template_data = template.to_template_data(_PUBLISHED_CONFIG).model_dump()

    assert template_data["org_memory"] is None


@pytest.mark.parametrize("template", get_all_templates(), ids=lambda template: template.agent_id)
def test_a_template_offering_extraction_never_asks_for_a_confirmation(template: UniversalAgentConfig):
    """API and bot clients cannot answer a confirmation, so the run would stop there; a broad extraction asks the user
    in the conversation instead."""
    if not template.knowledge_documents.enabled:
        pytest.skip("this template does not offer the document tools")
    rules = {rule.tool: rule.policy for rule in template.tool_loop.approvals}

    assert rules[EXTRACT_RECORDS_TOOL] == ToolApprovalPolicy.NEVER


def test_the_workplace_assistant_keeps_the_document_tools_off():
    """The everyday assistant: its users rarely need tables across documents, and fewer tools keep its choice
    reliable."""
    workplace = next(template for template in get_all_templates() if template.agent_id == "workplace-assistant")

    assert workplace.knowledge_documents.enabled is False


@pytest.mark.parametrize(
    ("locale", "never_adds_up", "only_ours", "unless_extracted"),
    [
        ("en", "Never add up amounts from search results", "our knowledge documents", "already extracted"),
        ("de", "Zähle nie Beträge aus Suchergebnissen", "unserer Wissensdokumente", "bereits extrahierte Tabelle"),
        ("fr", "N'additionne jamais des montants", "nos documents de connaissances", "tableau déjà extrait"),
        ("it", "Non sommare mai importi", "nostri documenti di conoscenza", "tabella già estratta"),
    ],
)
def test_the_knowledge_assistant_extracts_totals_instead_of_adding_up_a_search(
    locale: str, never_adds_up: str, only_ours: str, unless_extracted: str
):
    """Told only to search before every answer, it added up the invoices a search returned and gave a wrong total. The
    built-in prompt keeps attached files and tables already extracted out of a new extraction, so this must too."""
    knowledge = next(template for template in get_all_templates() if template.agent_id == "knowledge-assistant")
    totals = getattr(knowledge.instructions, locale).split("\n\n")[-1]

    assert EXTRACT_RECORDS_TOOL in totals
    assert never_adds_up in totals
    assert only_ours in totals
    assert unless_extracted in totals
    assert EXTRACT_RECORDS_TOOL not in knowledge.tool_loop.disabled_tools


def _general_assistant() -> UniversalAgentConfig:
    return next(template for template in get_all_templates() if template.agent_id == "general-assistant")


def test_the_general_assistant_is_shipped_first():
    """The main API creates every new tenant's default assistant from this template, found by its id; first, it is
    also the one the Admin UI lists first."""
    assert get_all_templates()[0].agent_id == "general-assistant"


def test_the_general_assistant_searches_and_reads_the_web_at_the_defaults():
    template_data = _general_assistant().to_template_data(_PUBLISHED_CONFIG).model_dump()

    assert template_data["web_search"] == WebSearchConfig().model_dump()
    assert template_data["web_fetch"] == WebFetchConfig().model_dump()


def test_the_general_assistant_keeps_documents_extraction_and_agent_tools_off():
    general = _general_assistant()

    assert general.knowledge_documents.enabled is False
    assert general.record_extraction == UniversalAgentConfig.model_fields["record_extraction"].default
    assert general.agent_tools is None


def test_the_general_assistant_keeps_every_memory_off():
    general = _general_assistant()

    assert general.user_memory.enable_user_memory_retrieval is False
    assert general.user_memory.enable_user_memory_storage is False
    assert general.org_memory is None


def test_the_general_assistant_disables_no_tool():
    assert _general_assistant().tool_loop.disabled_tools == []


def test_the_general_assistant_validates_under_a_generated_instance_id():
    """Each tenant's copy is stored under `general-assistant-<12 hex>`, which must still pass the id rules."""
    template_data = _general_assistant().to_template_data(_PUBLISHED_CONFIG).model_dump()
    template_data["agent_id"] = "general-assistant-0123456789ab"

    validated = _PUBLISHED_CONFIG.to_configurable_submission_model().model_validate(template_data)

    assert validated.agent_id == "general-assistant-0123456789ab"


@pytest.mark.parametrize(
    ("locale", "sentence"),
    [
        ("en", "If you have access to knowledge databases, search them."),
        ("de", "Wenn Sie Zugriff auf Wissensdatenbanken haben, durchsuchen Sie sie."),
        ("fr", "Si vous avez accès à des bases de connaissances, effectuez-y des recherches."),
        ("it", "Se avete accesso a banche dati di conoscenza, effettuate ricerche in esse."),
    ],
)
def test_the_general_assistant_searches_knowledge_only_when_the_user_has_some(locale: str, sentence: str):
    assert getattr(_general_assistant().instructions, locale).endswith(sentence)
