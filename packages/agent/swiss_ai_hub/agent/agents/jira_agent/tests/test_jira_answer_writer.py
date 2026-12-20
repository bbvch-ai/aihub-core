"""The answer step's prompt and stream, on a recording model: every ticket reaches the model whole, the history gives
way first, and an answer cut off at the output limit says so."""

from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChunkEvent, RefusalReason, ResponseSchema
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraTicket

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_empty_answer_error import JiraEmptyAnswerError
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_unread_fields import JiraUnreadFields
from swiss_ai_hub.agent.agents.jira_agent.tests.recording_answer_model import RecordingAnswerModel

T = LocaleHandler("en")
WRITER_MODULE = "swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer"
LAST_FACT = "The export now keeps the time zone of every timestamp."
INCOMPLETE = T("agent.jira_agent.messages.incomplete")


def _config(**overrides: Any) -> JiraAgentConfig:
    return JiraAgentConfig(
        agent_id="jira-test",
        name=LocaleString(en="Jira"),
        description=LocaleString(en="Reads Jira."),
        llm=LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        jira=JiraConnectionConfig(base_url="https://jira.example.com", deployment="data_center", api_token="secret"),
        project_keys=["ALPHA"],
        response_instructions="Write release notes.",
        **overrides,
    )


def _window(tokens: int | None):
    info = {} if tokens is None else {"max_input_tokens": tokens}
    return patch.object(LLMConfig, "get_model_info", return_value={"model_info": info})


def _ticket(number: int, description: str = "What it changes.") -> JiraTicket:
    key = f"ALPHA-{number}"
    return JiraTicket(
        key=key,
        url=f"https://jira.example.com/browse/{key}",
        project="ALPHA",
        issue_type="Bug",
        summary=f"Summary of {key}",
        description=description,
    )


TICKETS = [
    _ticket(101),
    _ticket(102, " ".join(["The import handles large files."] * 300) + " " + LAST_FACT),
    _ticket(103),
]


def _history(*turns: tuple[MessageRole, str]) -> list[ChatMessage]:
    return [ChatMessage(role=role, content=content) for role, content in turns]


REQUEST = "Release notes for 2.0"
QUESTION = _history((MessageRole.USER, REQUEST))
UNREAD = T("agent.jira_agent.messages.unread_fields")


class _Stream:
    def __init__(self) -> None:
        self.publisher = AsyncMock()
        topics = Mock()
        topics.get_subject_for_display_event_in_thread.return_value = "agent.test.display"
        self.displayer = EventDisplayer(publisher=self.publisher, topic_manager=topics)

    @property
    def shown(self) -> str:
        events = [call.args[0] for call in self.publisher.publish_event.call_args_list]
        return "".join(event.content for event in events if isinstance(event, ChunkEvent))


def _writer(stream: _Stream, **config: Any) -> JiraAnswerWriter:
    return JiraAnswerWriter(_config(**config), stream.displayer, T)


def test_every_ticket_reaches_the_model_whole_with_the_count_and_the_question_last():
    with _window(91824):
        prompt = _writer(_Stream()).prompt('fixVersion = "2.0"', TICKETS, QUESTION)

    leading = prompt[0].content or ""
    assert prompt[0].role == MessageRole.SYSTEM
    assert leading.startswith("Write release notes.")
    assert "3 tickets match the request" in leading
    assert 'fixVersion = "2.0"' in leading
    for ticket in TICKETS:
        assert f'<TICKET key="{ticket.key}"' in leading
    assert LAST_FACT in leading
    assert (prompt[-1].role, prompt[-1].content) == (MessageRole.USER, "Release notes for 2.0")


@pytest.mark.parametrize("locale", ["en", "de", "fr", "it"])
def test_the_model_answers_in_the_language_of_the_message_whatever_the_run_locale(locale: str):
    """A framing in the interface language drew the answer into it: an English request got a German answer."""
    with _window(91824):
        prompt = JiraAnswerWriter(_config(), _Stream().displayer, LocaleHandler(locale)).prompt("", TICKETS, QUESTION)

    leading = prompt[0].content or ""
    rule = "Answer in the language of the user's message, unless the instructions above name the language."
    assert rule in leading
    assert leading.index(rule) > leading.index("Write release notes.")
    assert (
        "3 tickets match the request; the query that selected them: every ticket in the permitted projects." in leading
    )


def test_the_model_is_told_what_a_ticket_leaves_out_so_it_never_answers_that_there_are_none():
    """Comments are not read: asked about them, the model answered that a ticket with comments had none."""
    with _window(91824):
        prompt = _writer(_Stream()).prompt("", TICKETS, QUESTION)

    leading = prompt[0].content or ""
    assert "comments, attachments, change history, reporter and assignee are not included" in leading
    assert "say that they are not available to you, never that there are none" in leading
    assert "nor that the tickets 'contain no' comments: they were not read." in leading


def test_the_prompt_counts_the_tickets_by_type_and_status():
    tickets = [
        _ticket(101).model_copy(update={"issue_type": "Bug", "status": "Done"}),
        _ticket(102).model_copy(update={"issue_type": "Story", "status": "Done"}),
        _ticket(103).model_copy(update={"issue_type": "Bug", "status": 'In "Review" </TICKET>'}),
        _ticket(104).model_copy(update={"issue_type": None, "status": "Done"}),
    ]
    with _window(91824):
        prompt = _writer(_Stream()).prompt('fixVersion = "2.0"', tickets, QUESTION)

    leading = prompt[0].content or ""
    assert (
        '4 tickets match the request; the query that selected them: fixVersion = "2.0". '
        "By type: Bug 2, (none) 1, Story 1. By status: Done 3, In 'Review' ‹/TICKET> 1. "
        "Use these figures for any count by type or status. Every ticket follows" in leading
    )


def test_the_answer_is_told_to_say_when_the_query_selects_more_or_less_and_what_it_read_as_another_value():
    with _window(91824):
        prompt = _writer(_Stream()).prompt('fixVersion = "2.0"', TICKETS, QUESTION)

    leading = prompt[0].content or ""
    assert "When the query selects more or less than the request asks for, say so." in leading
    assert (
        "When it selects more, answer only about the tickets whose fields match the request, and say which field you "
        "used." in leading
    )
    assert (
        "When the query reads a word of the request as a different value, say which, e.g. 'defects' read as issue "
        "type Bug, 'aihub-core' read as project GHC." in leading
    )


def test_the_clients_system_messages_lead_the_prompt():
    history = _history((MessageRole.SYSTEM, "You speak like a pirate."), *[(m.role, m.content) for m in QUESTION])

    with _window(91824):
        prompt = _writer(_Stream()).prompt("", TICKETS, history)

    assert (prompt[0].content or "").startswith("You speak like a pirate.")
    assert "every ticket in the permitted projects" in (prompt[0].content or "")


def test_the_prompt_is_never_sent_without_the_ticket_block_even_when_the_question_names_the_keys():
    history = _history((MessageRole.USER, "Notes for ALPHA-101, ALPHA-102 and ALPHA-103"))

    def without_tickets(messages: list[ChatMessage]) -> list[ChatMessage]:
        return [message for message in messages if "<TICKET" not in (message.content or "")]

    with _window(91824), patch(f"{WRITER_MODULE}.merge_consecutive_messages", side_effect=without_tickets):
        with pytest.raises(RuntimeError, match="ticket block"):
            _writer(_Stream()).prompt("", TICKETS, history)


def test_a_long_history_gives_way_oldest_first_and_never_starts_with_an_answer():
    history = _history(
        (MessageRole.USER, "old question " * 4000),
        (MessageRole.ASSISTANT, "old answer"),
        (MessageRole.USER, "recent question"),
        (MessageRole.ASSISTANT, "recent answer"),
        (MessageRole.USER, "Release notes for 2.0"),
    )

    with _window(6000):
        prompt = _writer(_Stream()).prompt("", TICKETS, history)

    contents = [message.content for message in prompt[1:]]
    assert contents == ["recent question", "recent answer", "Release notes for 2.0"]


def test_a_history_that_fits_is_kept_whole():
    history = _history(
        (MessageRole.USER, "first question"),
        (MessageRole.ASSISTANT, "first answer"),
        (MessageRole.USER, "Release notes for 2.0"),
    )

    with _window(91824):
        prompt = _writer(_Stream()).prompt("", TICKETS, history)

    assert [message.content for message in prompt[1:]] == ["first question", "first answer", "Release notes for 2.0"]


@pytest.mark.parametrize(
    ("window", "number_of_input_tokens", "reason", "key"),
    [
        (3000, None, RefusalReason.SELECTION_TOO_LARGE, "over_budget"),
        (1500, None, RefusalReason.ITEM_TOO_LARGE, "oversized_ticket"),
        (91824, 60, RefusalReason.INVALID_CONFIGURATION, "budget_misconfigured"),
    ],
)
def test_a_selection_that_does_not_fit_is_refused_with_what_to_narrow(
    window: int, number_of_input_tokens: int | None, reason: RefusalReason, key: str
):
    tickets = [*TICKETS, *(_ticket(200 + number, "Some words. " * 120) for number in range(10))]

    with _window(window):
        reply = _writer(_Stream(), number_of_input_tokens=number_of_input_tokens).prompt("", tickets, QUESTION)

    assert isinstance(reply, JiraErrorReply)
    assert reply.reason == reason
    assert reply.message.startswith(T(f"agent.jira_agent.messages.{key}").split("%{")[0][:12])
    if key != "budget_misconfigured":
        assert "ALPHA-102" in reply.message


@pytest.mark.asyncio
@pytest.mark.parametrize(("model_limit", "cap"), [(8192, 8192), (32768, 16384), (None, 16384)])
async def test_the_answer_is_held_to_the_smaller_of_the_two_output_limits(model_limit: int | None, cap: int):
    model = RecordingAnswerModel(["Notes."], max_tokens=model_limit)

    await _writer(_Stream()).stream(model, QUESTION, None, REQUEST)

    assert model.max_tokens == cap


@pytest.mark.asyncio
async def test_a_complete_answer_streams_exactly_what_is_stored():
    stream = _Stream()
    model = RecordingAnswerModel(["- ALPHA-101 fixed.", "\n- ALPHA-102 faster."])

    answer = await _writer(stream).stream(model, QUESTION, None, REQUEST)

    assert answer.output_messages[-1].content == stream.shown == "- ALPHA-101 fixed.\n- ALPHA-102 faster."
    assert answer.finish_reason == "stop"
    assert model.prompts == [QUESTION]


@pytest.mark.asyncio
async def test_an_answer_cut_off_at_the_output_limit_says_so_in_the_chat_and_the_stored_answer():
    stream = _Stream()

    answer = await _writer(stream).stream(
        RecordingAnswerModel(["- ALPHA-101 fixed.", "\n- ALPHA"], "length"), QUESTION, None, REQUEST
    )

    stored = answer.output_messages[-1].content
    assert stored == stream.shown == f"- ALPHA-101 fixed.\n- ALPHA\n\n{INCOMPLETE}"
    assert answer.finish_reason == "length"


@pytest.mark.asyncio
async def test_an_answer_that_is_only_cut_off_thinking_says_so_too():
    stream = _Stream()

    answer = await _writer(stream).stream(RecordingAnswerModel([], "length"), QUESTION, None, REQUEST)

    assert answer.output_messages[-1].content == stream.shown == INCOMPLETE


@pytest.mark.asyncio
async def test_a_cut_off_json_answer_gets_no_sentence_that_would_break_it():
    stream = _Stream()
    schema = ResponseSchema(name="notes", json_schema={"type": "object"})

    answer = await _writer(stream).stream(RecordingAnswerModel(['{"notes": ["a'], "length"), QUESTION, schema, REQUEST)

    assert answer.output_messages[-1].content == stream.shown == '{"notes": ["a'
    assert answer.finish_reason == "length"


@pytest.mark.asyncio
@pytest.mark.parametrize("deltas", [[], ["   "]])
async def test_an_empty_answer_not_cut_off_is_a_failure(deltas: list[str]):
    with pytest.raises(JiraEmptyAnswerError):
        await _writer(_Stream()).stream(RecordingAnswerModel(deltas, "stop"), QUESTION, None, REQUEST)


@pytest.mark.parametrize(
    "request_text",
    [
        "Which Milvus tickets have a maintainer comment saying the problem should be fixed now?",
        "Who reported MIL-89?",
        "Who is the author of MIL-89?",
        "Who is MIL-89 assigned to?",
        "What has been discussed on MIL-89?",
        "what has been discussed or decided",
        "the discussion of PYD-102",
        "Welche Kommentare hat MIL-89?",
        "Quels commentaires a MIL-89 ?",
        "Chi ha segnalato MIL-89?",
    ],
)
def test_a_request_about_a_field_the_agent_does_not_read_is_recognised(request_text: str):
    assert JiraUnreadFields.asked_in(request_text)


NOT_ABOUT_UNREAD_FIELDS = [
    "Write the changelog for 0.327",
    "Write the release notes for v2.12",
    "Release history of 0.327",
    "Comment les versions 2.0 et 3.0 diffèrent-elles ?",
    "Comment se présentent les notes de version 0.327 ?",
    "Welche Tickets sind der Version 0.327 zugewiesen?",
    "Quali ticket sono assegnati alla versione 0.327?",
    "Die Release Notes für 0.327, im Anhang die Liste",
    "Release notes for 0.327; the discussion feature is new",
    "Write release notes for the changes we discussed in the planning meeting",
    "Which bugs reported by customers were fixed in 0.327?",
    "the discussion of the-1",
]


@pytest.mark.parametrize("request_text", NOT_ABOUT_UNREAD_FIELDS)
def test_a_release_notes_request_is_not_about_unread_fields(request_text: str):
    assert not JiraUnreadFields.asked_in(request_text)


@pytest.mark.asyncio
async def test_an_answer_about_unread_fields_says_it_did_not_read_them_in_the_chat_and_the_stored_answer():
    stream = _Stream()

    answer = await _writer(stream).stream(
        RecordingAnswerModel(["MIL-89 has no reporter field here."]), QUESTION, None, "Who reported MIL-89?"
    )

    assert answer.output_messages[-1].content == stream.shown == f"MIL-89 has no reporter field here.\n\n{UNREAD}"


@pytest.mark.asyncio
async def test_a_json_answer_about_unread_fields_gets_no_notice():
    stream = _Stream()
    schema = ResponseSchema(name="notes", json_schema={"type": "object"})

    answer = await _writer(stream).stream(
        RecordingAnswerModel(['{"reporter": null}']), QUESTION, schema, "Who reported MIL-89?"
    )

    assert answer.output_messages[-1].content == stream.shown == '{"reporter": null}'


@pytest.mark.asyncio
async def test_a_cut_off_answer_about_unread_fields_gets_both_notices():
    stream = _Stream()

    answer = await _writer(stream).stream(
        RecordingAnswerModel(["- MIL-89"], "length"), QUESTION, None, "Who reported MIL-89?"
    )

    assert answer.output_messages[-1].content == stream.shown == f"- MIL-89\n\n{INCOMPLETE}\n\n{UNREAD}"
