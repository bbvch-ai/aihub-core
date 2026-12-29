"""Guards on the shipped profile templates.

The connection assertions are the reason this file exists: the whole nested `jira` group, token included, is
serialized into the discovery event and rendered in the Admin UI, so a template with a real URL or token would leak it
to every user who can see the Templates tab.
"""

from unittest.mock import AsyncMock, Mock

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChunkEvent, NoticeEvent
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString

from app.jira_agent.templates import get_all_templates
from swiss_ai_hub.agent.agents.jira_agent import JiraAgent, JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_notices import JiraNotices
from swiss_ai_hub.agent.agents.jira_agent.tests.recording_answer_model import RecordingAnswerModel
from swiss_ai_hub.agent.agents.jira_agent.tests.test_jira_answer_writer import NOT_ABOUT_UNREAD_FIELDS
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop import ToolLoop

_LOCALES = ("de", "en", "fr", "it")

_TEMPLATES = get_all_templates()


@pytest.fixture(params=_TEMPLATES, ids=lambda template: template.agent_id)
def template(request: pytest.FixtureRequest) -> JiraAgentConfig:
    return request.param


def test_the_release_notes_quality_review_and_questions_templates_are_shipped():
    assert [template.agent_id for template in _TEMPLATES] == [
        "release-notes",
        "ticket-quality-review",
        "ticket-questions",
    ]


def test_no_jira_connection_is_shipped(template: JiraAgentConfig):
    assert template.jira.base_url == ""
    assert template.jira.email == ""
    assert template.jira.api_token == ""
    assert template.projects() == []


def test_a_template_survives_the_round_trip_through_a_stored_profile(template: JiraAgentConfig):
    stored = JiraAgentConfig.model_validate(template.model_dump(mode="json"))

    assert stored.query_instructions == template.query_instructions
    assert stored.response_instructions == template.response_instructions
    assert stored.mandatory_filter == template.mandatory_filter


def test_each_template_has_instructions_of_its_own():
    assert len({template.query_instructions for template in _TEMPLATES}) == len(_TEMPLATES)
    assert len({template.response_instructions for template in _TEMPLATES}) == len(_TEMPLATES)


def test_every_template_uses_the_model_that_left_out_the_fewest_tickets(template: JiraAgentConfig):
    """On a real release of 119 tickets, Kimi left out at most one and Gemma 10 or more (ADR 2026_12_17)."""
    assert template.llm.model_name == "text-generation/Kimi-K2.6"


def test_a_long_answer_has_time_to_stream(template: JiraAgentConfig):
    assert template.llm.default_parameter.timeout == 300.0


def test_name_and_description_are_translated(template: JiraAgentConfig):
    for field in (template.name, template.description):
        assert isinstance(field, LocaleString)
        for locale in _LOCALES:
            assert getattr(field, locale)


def test_a_calling_agent_is_told_to_send_one_complete_request(template: JiraAgentConfig):
    assert "one complete" in template.description.en
    assert "each call starts a new conversation" in template.description.en


def test_a_calling_agent_learns_what_the_assistant_does_not_read(template: JiraAgentConfig):
    """A calling model that does not know comments are left out asks for them and passes on "there are none"."""
    left_out = "work logs or the content of attached files" if template.use_tool_loop else "comments"

    assert f"It does not read {left_out}" in template.description.en


def test_only_the_questions_use_tool_loop_mode():
    """Release notes and reviews need every ticket in full."""
    assert [template.agent_id for template in _TEMPLATES if template.use_tool_loop] == ["ticket-questions"]


def test_a_template_ships_no_settings_of_the_tool_loop(template: JiraAgentConfig):
    data = template.to_template_data(ToolLoop.published_config(JiraAgentConfig.as_form(), JiraAgent)).model_dump()

    assert "use_tool_loop" in data
    assert "tool_loop" not in data


def test_the_quality_review_selects_tickets_without_judging_them_in_the_query():
    """A condition such as `description !~ "acceptance criteria"` left every other ticket of the version unreviewed."""
    [review] = [template for template in _TEMPLATES if template.agent_id == "ticket-quality-review"]

    assert "never filter on what the review judges" in review.query_instructions


def test_the_quality_review_of_a_version_covers_its_done_tickets():
    """A request for the tickets of a version, in German or Italian, was read as its open tickets."""
    [review] = [template for template in _TEMPLATES if template.agent_id == "ticket-quality-review"]

    assert "Add no condition on the status" in review.query_instructions


def test_the_quality_review_does_not_take_a_long_description_for_acceptance_criteria():
    """The review called a ticket with a reproduction log and an analysis fine although it lists no criteria."""
    [review] = [template for template in _TEMPLATES if template.agent_id == "ticket-quality-review"]

    assert "only when its description lists them as such" in review.response_instructions


def test_release_notes_link_every_ticket_a_bullet_covers():
    """The acceptance run checks that merged changes keep the source links of each of their tickets."""
    [release_notes] = [template for template in _TEMPLATES if template.agent_id == "release-notes"]

    assert "markdown links to their URLs" in release_notes.response_instructions
    assert "Every ticket is linked in exactly one bullet" in release_notes.response_instructions
    assert "also one without a visible change" in release_notes.response_instructions
    assert "do not show ticket keys or links" not in release_notes.response_instructions


def test_release_notes_keep_tickets_that_are_not_done_in_a_section_of_their_own():
    [release_notes] = [template for template in _TEMPLATES if template.agent_id == "release-notes"]

    assert 'Tickets marked done="no" go in a last section "Not yet done"' in release_notes.response_instructions
    assert '"Noch nicht erledigt" in German' in release_notes.response_instructions
    assert "the bullet and link rules above apply there too" in release_notes.response_instructions


def test_the_quality_review_asks_every_ticket_type_for_acceptance_criteria_and_nothing_bug_specific():
    """A bug-only rule (steps to reproduce) made the acceptance run report a bug with acceptance criteria as lacking
    them; the review checks the same things on every ticket."""
    [review] = [template for template in _TEMPLATES if template.agent_id == "ticket-quality-review"]

    assert "it has acceptance criteria that can be checked" in review.response_instructions
    assert "reproduce" not in review.response_instructions
    assert "a bug" not in review.response_instructions


@pytest.mark.asyncio
@pytest.mark.parametrize("request_text", NOT_ABOUT_UNREAD_FIELDS)
async def test_a_release_notes_answer_gets_no_unread_fields_notice(request_text: str):
    [release_notes] = [template for template in _TEMPLATES if template.agent_id == "release-notes"]
    publisher, topics = AsyncMock(), Mock()
    topics.get_subject_for_display_event_in_thread.return_value = "agent.test.display"
    displayer = EventDisplayer(publisher=publisher, topic_manager=topics)
    writer = JiraAnswerWriter(release_notes, displayer, LocaleHandler("en"))
    question = [ChatMessage(role=MessageRole.USER, content=request_text)]

    answer = await writer.stream(RecordingAnswerModel(["- ALPHA-101 fixed."]), question, None)
    notes = await JiraNotices.answer(answer, request_text, [], displayer, LocaleHandler("en"))

    shown = [call.args[0] for call in publisher.publish_event.call_args_list]
    streamed = "".join(event.content for event in shown if isinstance(event, ChunkEvent))
    assert answer.output_messages[-1].content == streamed == "- ALPHA-101 fixed."
    assert notes == []
    assert not any(isinstance(event, NoticeEvent) for event in shown)
