"""Profile templates offered in the Admin UI's Templates tab.

The Jira connection must stay empty in every template. `Form.to_template_data` filters on `get_configurable_fields()`,
which walks top-level fields only, so the whole `jira` group is dumped into the template, broadcast in the discovery
event and rendered in the Admin UI. A URL, an e-mail or a token set here would travel with it.
"""

from swiss_ai_hub.agent.agents.jira_agent import JiraAgentConfig


def get_all_templates() -> list[JiraAgentConfig]:
    from .release_notes import build as build_release_notes
    from .ticket_quality_review import build as build_ticket_quality_review
    from .ticket_questions import build as build_ticket_questions

    return [
        build_release_notes(),
        build_ticket_quality_review(),
        build_ticket_questions(),
    ]
