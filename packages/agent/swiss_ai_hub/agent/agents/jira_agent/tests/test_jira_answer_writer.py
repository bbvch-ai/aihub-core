"""The answer step's prompt and stream, on a recording model: every ticket reaches the model whole, the history gives
way first, and an answer cut off at the output limit says so."""

import re
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChunkEvent, LLMEvent, RefusalReason, ResponseSchema
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraTicket

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer import JiraAnswerWriter
from swiss_ai_hub.agent.agents.jira_agent.jira_empty_answer_error import JiraEmptyAnswerError
from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jira_unread_fields import JiraUnreadFields
from swiss_ai_hub.agent.agents.jira_agent.tests.recording_answer_model import RecordingAnswerModel

T = LocaleHandler("en")
WRITER_MODULE = "swiss_ai_hub.agent.agents.jira_agent.jira_answer_writer"
LAST_FACT = "The export now keeps the time zone of every timestamp."
INCOMPLETE = T("agent.jira_agent.messages.incomplete")
DISCLOSURE = (
    "Unless a fact below already says so: when the query selects more or less than the request asks for, say so; "
    "when it selects more, answer only about the tickets whose fields match the request, and say which field you "
    "used; when it reads a word of the request as a different value, say which."
)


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
    assert DISCLOSURE in leading
    assert "Facts about the query" not in leading, "no facts without notes"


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

    writer = _writer(_Stream())
    with _window(91824), patch(f"{WRITER_MODULE}.merge_consecutive_messages", side_effect=without_tickets):
        with pytest.raises(RuntimeError, match="ticket block"):
            writer.prompt("", TICKETS, history)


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


NOTES_SCHEMA = ResponseSchema(
    name="notes",
    json_schema={"type": "object", "properties": {"notes": {"type": "array"}}, "required": ["notes"]},
)


@pytest.mark.asyncio
@pytest.mark.parametrize("cut_off", ['{"notes": ["a', '{"summary": "a"}'])
async def test_a_cut_off_json_answer_ends_as_a_refusal_instead_of_a_correction_that_could_drop_tickets(cut_off: str):
    """A correction asked only to make the cut-off JSON valid may close the brackets and leave tickets out."""
    stream = _Stream()

    reply = await _writer(stream).stream(RecordingAnswerModel([cut_off], "length"), QUESTION, NOTES_SCHEMA, REQUEST)

    assert isinstance(reply, JiraErrorReply)
    assert reply.reason == RefusalReason.SELECTION_TOO_LARGE
    assert reply.message == T("agent.jira_agent.messages.json_cut_short")
    assert stream.shown == cut_off


@pytest.mark.asyncio
async def test_complete_json_the_limit_cut_off_in_trailing_whitespace_is_handed_on_unchanged():
    """Some models pad a finished answer with blank lines until the limit; the JSON itself is whole."""
    stream = _Stream()
    deltas = ['{"notes": ["ALPHA-101 fixed"]}', "\n   \n  "]

    answer = await _writer(stream).stream(RecordingAnswerModel(deltas, "length"), QUESTION, NOTES_SCHEMA, REQUEST)

    assert isinstance(answer, LLMEvent), answer
    assert answer.output_messages[-1].content == stream.shown == "".join(deltas)
    assert answer.finish_reason == "length"


@pytest.mark.asyncio
async def test_a_json_answer_cut_off_while_thinking_is_left_to_the_correction():
    """With no text there is nothing partial to keep: the correction runs with thinking off and may still answer."""
    stream = _Stream()
    schema = ResponseSchema(name="notes", json_schema={"type": "object"})

    answer = await _writer(stream).stream(RecordingAnswerModel([], "length"), QUESTION, schema, REQUEST)

    assert answer.output_messages[-1].content == stream.shown == ""
    assert answer.finish_reason == "length"


@pytest.mark.asyncio
@pytest.mark.parametrize("deltas", [[], ["   "]])
async def test_an_empty_answer_not_cut_off_is_a_failure(deltas: list[str]):
    writer = _writer(_Stream())
    model = RecordingAnswerModel(deltas, "stop")
    with pytest.raises(JiraEmptyAnswerError):
        await writer.stream(model, QUESTION, None, REQUEST)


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


NOTES = [
    (
        JiraQueryNote(kind="clause_dropped", field="component", values=["aihub-core"]),
        '*Jira does not know the component "aihub-core", so the query ran without it: it did not select tickets by the '
        'component "aihub-core".*',
    ),
    (
        JiraQueryNote(kind="value_is_project", field="component", values=["aihub-core"], used=["GHC"]),
        '*The query read "aihub-core" as project GHC, not as a component, so it did not filter by component.*',
    ),
    (
        JiraQueryNote(kind="field_missing", field="components", values=[]),
        '*Jira does not know the field "components", so the query ran without it.*',
    ),
    (
        JiraQueryNote(kind="exclusion_dropped", field="component", values=["X"]),
        '*Jira does not know the component "X", so no ticket has it and there was nothing to leave out.*',
    ),
    (
        JiraQueryNote(kind="narrowed", field="issuetype", values=["Feature", "Enhancement"], used=["Bug"]),
        "*Jira does not know the issuetype Feature, Enhancement, so the query kept only Bug: it does not cover "
        "Feature, Enhancement.*",
    ),
    (
        JiraQueryNote(kind="value_replaced", field="issuetype", values=["Defect"], used=["Bug"]),
        '*Jira does not know the issuetype "Defect"; the query selected tickets by Bug instead, not by "Defect".*',
    ),
    (
        JiraQueryNote(kind="value_moved", field="component", values=["aihub-core"], how="summary ~"),
        '*Jira does not know the component "aihub-core"; the query looked for it with a summary ~ search instead.*',
    ),
    (
        JiraQueryNote(kind="project_word", field="project", values=["aihub-core"], used=["GHC"]),
        '*The query read "aihub-core" as project GHC.*',
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("note", "sentence"), NOTES, ids=[note.kind for note, _ in NOTES])
async def test_each_note_on_the_query_ends_the_answer_with_its_sentence(note: JiraQueryNote, sentence: str):
    stream = _Stream()

    answer = await _writer(stream).stream(RecordingAnswerModel(["- ALPHA-101"]), QUESTION, None, REQUEST, [note])

    assert answer.output_messages[-1].content == stream.shown == f"- ALPHA-101\n\n{sentence}"


@pytest.mark.parametrize("locale", ["de", "fr", "it"])
@pytest.mark.parametrize(("note", "sentence"), NOTES, ids=[note.kind for note, _ in NOTES])
def test_each_note_has_its_own_sentence_in_every_language(note: JiraQueryNote, sentence: str, locale: str):
    translated = note.sentence(LocaleHandler(locale))

    assert translated != sentence
    assert "%{" not in translated
    assert "agent.jira_agent" not in translated
    assert all(value in translated for value in [*note.values, *note.used, note.how])


@pytest.mark.asyncio
async def test_the_notes_follow_the_cut_off_notice_and_precede_the_unread_fields_notice():
    stream = _Stream()
    notes = [note for note, _ in NOTES[:2]]

    answer = await _writer(stream).stream(
        RecordingAnswerModel(["- MIL-89"], "length"), QUESTION, None, "Who reported MIL-89?", notes
    )

    sentences = [sentence for _, sentence in NOTES[:2]]
    expected = "\n\n".join(["- MIL-89", INCOMPLETE, *sentences, UNREAD])
    assert answer.output_messages[-1].content == stream.shown == expected


@pytest.mark.asyncio
async def test_a_json_answer_gets_no_note_sentence():
    stream = _Stream()
    schema = ResponseSchema(name="notes", json_schema={"type": "object"})

    answer = await _writer(stream).stream(
        RecordingAnswerModel(['{"notes": []}']), QUESTION, schema, REQUEST, [NOTES[0][0]]
    )

    assert answer.output_messages[-1].content == stream.shown == '{"notes": []}'


def test_the_facts_about_the_query_follow_the_disclosure_rule_only_when_there_are_notes():
    notes = [note for note, _ in NOTES]
    with _window(91824):
        leading = _writer(_Stream()).prompt('fixVersion = "2.0"', TICKETS, QUESTION, notes)[0].content or ""

    facts = (
        "Facts about the query: the query was not filtered by the component 'aihub-core'; do not say it was; "
        "the query read 'aihub-core' as project GHC, not as a component, so it did not filter by component; "
        "Jira does not know the field 'components'; the query ran without it; "
        "Jira knows no component 'X'; there was nothing to leave out; "
        "the query kept only Bug; it does not cover Feature, Enhancement; "
        "the query selected by Bug, not by 'Defect'; "
        "the query looked for 'aihub-core' with a summary ~ search; "
        "the query read 'aihub-core' as project GHC."
    )
    assert facts in leading
    language = "Answer in the language of the user's message"
    assert leading.index(DISCLOSURE) < leading.index(facts) < leading.index(language)
    assert not re.search(r"are not .*tickets", facts)


GROUPED = "The tickets are grouped under headings by fix version and type; place each ticket where its heading puts it."


@pytest.mark.parametrize(
    ("condition", "grouped"), [('fixVersion in ("2.0", "3.0")', True), ('fixVersion = "2.0"', False)]
)
def test_a_comparison_of_versions_reaches_the_model_grouped_and_is_told_so(condition: str, grouped: bool):
    tickets = [
        _ticket(101).model_copy(update={"fix_versions": ["3.0"]}),
        _ticket(102).model_copy(update={"fix_versions": ["2.0"], "issue_type": "Story"}),
        _ticket(103).model_copy(update={"fix_versions": ["2.0"]}),
    ]
    with _window(91824):
        leading = _writer(_Stream()).prompt(condition, tickets, QUESTION)[0].content or ""

    assert (GROUPED in leading) is grouped
    assert ("### Fix version 2.0 · Bug (1)" in leading) is grouped
    for ticket in tickets:
        assert f'<TICKET key="{ticket.key}"' in leading
