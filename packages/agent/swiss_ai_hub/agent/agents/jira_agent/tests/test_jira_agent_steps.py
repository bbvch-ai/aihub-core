"""The blueprint's steps called directly, on a fake Jira and scripted models: each outcome ends as the refusal a
caller can act on, and the answer reads every ticket."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import (
    ChunkEvent,
    ConversationContextualizedEvent,
    LLMEvent,
    LLMStopEvent,
    NotAMetaQuestionEvent,
    NoticeEvent,
    NoticeKind,
    RefusalReason,
    RefusalStopEvent,
    ResponseSchema,
    UserMessageEvent,
)
from swiss_ai_hub.core.generative_ai import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler, LocaleString
from swiss_ai_hub.core.jira import (
    JiraAuthenticationError,
    JiraConnectionConfig,
    JiraError,
    JiraInvalidQueryError,
    JiraTicket,
    JiraTicketSearch,
    JiraTooManyTicketsError,
    JiraVersion,
)
from swiss_ai_hub.core.testing.auth_utils import fake_user

from swiss_ai_hub.agent.agents.jira_agent import JiraAgent, JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.events.jira_query_written_event import JiraQueryWrittenEvent
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote
from swiss_ai_hub.agent.agents.jira_agent.jql_reading import JqlReading
from swiss_ai_hub.agent.agents.jira_agent.jql_source import JqlSource
from swiss_ai_hub.agent.agents.jira_agent.tests.fake_jira_session import FakeJiraSession
from swiss_ai_hub.agent.agents.jira_agent.tests.recording_answer_model import RecordingAnswerModel
from swiss_ai_hub.agent.agents.jira_agent.tests.scripted_query_model import ScriptedQueryModel
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation

T = LocaleHandler("en")
CONVERSATION_MODULE = "swiss_ai_hub.agent.capabilities.conversation.conversation"
AGENT_MODULE = "swiss_ai_hub.agent.agents.jira_agent.jira_agent"
FILTER = 'labels = "customer-visible"'
TICKETS = [
    JiraTicket(
        key=key,
        url=f"https://jira.example.com/browse/{key}",
        project="ALPHA",
        issue_type="Bug",
        summary=f"Summary of {key}",
    )
    for key in ("ALPHA-101", "ALPHA-102")
]

VERSIONS = [JiraVersion(id="10010", name="2.0", project="ALPHA")]


def _config(**overrides: Any) -> JiraAgentConfig:
    fields: dict[str, Any] = {
        "agent_id": "jira-test",
        "name": LocaleString(en="Jira"),
        "description": LocaleString(en="Reads Jira."),
        "llm": LLMConfig(model_name="text-generation/gemma-4-31B-it"),
        "jira": JiraConnectionConfig(base_url="https://jira.example.com", deployment="data_center", api_token="secret"),
        "project_keys": ["ALPHA"],
        "mandatory_filter": FILTER,
    }
    return JiraAgentConfig(**{**fields, **overrides})


def _displayer() -> EventDisplayer:
    """A real displayer, since the answer is streamed through it; only publishing is mocked."""
    topics = Mock()
    topics.get_subject_for_display_event_in_thread.return_value = "agent.test.display"
    return EventDisplayer(publisher=AsyncMock(), topic_manager=topics)


def _contextualized(text: str = "What changed in 2.0?") -> ConversationContextualizedEvent:
    return ConversationContextualizedEvent(history=[ChatMessage(role=MessageRole.USER, content=text)], query=text)


class _Jira:
    """Hands out one fake session per opening, or fails the opening, and keeps the connections it was opened with."""

    def __init__(self, session: FakeJiraSession | None = None, error: JiraError | None = None):
        self.session = session or FakeJiraSession(versions=VERSIONS)
        self.error = error
        self.connections: list[JiraConnectionConfig] = []

    @asynccontextmanager
    async def open(self, connection: JiraConnectionConfig, project_keys: list[str]) -> AsyncIterator[FakeJiraSession]:
        self.connections.append(connection)
        if self.error:
            raise self.error
        yield self.session


@pytest.fixture
def platform() -> Iterator[dict[str, Any]]:
    stubbed: dict[str, Any] = {"jira": _Jira(), "model": None}

    @asynccontextmanager
    async def model(self: LLMConfig, displayer: Any, extra_headers: Any = None, user: Any = None) -> AsyncIterator[Any]:
        yield stubbed["model"]

    with (
        patch.object(JiraTicketSearch, "session", side_effect=lambda *args: stubbed["jira"].open(*args)),
        patch.object(LLMConfig, "cost_reporting_llm", model),
        patch.object(LLMConfig, "get_model_info", return_value={"model_info": {"max_input_tokens": 91824}}),
    ):
        yield stubbed


async def _write(config: JiraAgentConfig, displayer: AsyncMock | None = None, request: str | None = None) -> Any:
    ctx = _contextualized(request) if request else _contextualized()
    return await JiraAgent().write_query_step(ctx, config, displayer or AsyncMock(), T, user=fake_user())


async def _answer(
    config: JiraAgentConfig,
    condition: str = 'fixVersion = "2.0"',
    displayer: EventDisplayer | None = None,
    notes: list[JiraQueryNote] | None = None,
):
    query = JiraQueryWrittenEvent(condition=condition, source=JqlSource.GENERATED, attempts=1, notes=notes or [])
    run_context = MagicMock(get=AsyncMock(return_value=None))
    return await JiraAgent().answer_step(
        query, _contextualized(), config, run_context, displayer or _displayer(), T, user=fake_user()
    )


def _published(displayer: EventDisplayer) -> list[Any]:
    return [call.args[0] for call in displayer.publisher.publish_event.call_args_list]


def _chunks(displayer: EventDisplayer) -> str:
    return "".join(event.content for event in _published(displayer) if isinstance(event, ChunkEvent))


def _notices(displayer: EventDisplayer) -> list[tuple[NoticeKind, str]]:
    return [(event.kind, event.message) for event in _published(displayer) if isinstance(event, NoticeEvent)]


def _refusal(completion: Any) -> RefusalStopEvent:
    assert isinstance(completion, Conversation.CompleteRequest)
    assert isinstance(completion.stop, RefusalStopEvent)
    return completion.stop


@pytest.mark.asyncio
async def test_the_message_is_not_inspected_for_a_meta_question():
    start = UserMessageEvent(
        messages=[ChatMessage(role=MessageRole.USER, content="What changed in 2.0?")], user=fake_user(), locale="en"
    )

    with patch.object(LLMConfig, "get_model_info", return_value={"model_info": {}}):
        request = await JiraAgent().contextualize_step(start, _config())
    with patch(f"{CONVERSATION_MODULE}.do_detect_meta_question", new=AsyncMock()) as detect:
        cleared = await Conversation.inspect_message_step(
            JiraAgent(), request, _config(), MagicMock(get=AsyncMock(return_value=None)), AsyncMock(), T
        )

    assert request.user_query is None
    assert request.history[-1].content == "What changed in 2.0?"
    assert isinstance(cleared, NotAMetaQuestionEvent)
    detect.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_query_step_writes_the_condition_on_the_profiles_own_connection(platform: dict[str, Any]):
    platform["model"] = ScriptedQueryModel(JqlReading(condition='fixVersion = "2.0"', source=JqlSource.GENERATED))

    written = await _write(_config())

    assert isinstance(written, JiraQueryWrittenEvent)
    assert written.condition == 'fixVersion = "2.0"'
    assert platform["model"].max_tokens == 8192
    assert platform["jira"].connections[0].max_tickets == 1000


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (JiraAuthenticationError("https://jira.example.com", 401), RefusalReason.ACCESS_DENIED),
        (JiraTooManyTicketsError(300, None), RefusalReason.TOO_MANY_RESULTS),
    ],
)
async def test_a_jira_failure_in_the_query_step_ends_as_a_refusal(
    platform: dict[str, Any], error: JiraError, reason: RefusalReason
):
    platform["jira"] = _Jira(error=error)
    displayer = AsyncMock()

    refusal = _refusal(await _write(_config(), displayer))

    assert refusal.reason == reason
    assert refusal.output_messages[0].content == displayer.display_chunk.await_args.args[0]


@pytest.mark.asyncio
async def test_an_invalid_filter_is_a_configuration_problem(platform: dict[str, Any]):
    platform["jira"] = _Jira(FakeJiraSession(rejected={FILTER: ["The operator '=' is not supported."]}))
    platform["model"] = ScriptedQueryModel(JqlReading(condition="type = Bug", source=JqlSource.GENERATED))

    refusal = _refusal(await _write(_config()))

    assert refusal.reason == RefusalReason.INVALID_CONFIGURATION
    assert refusal.output_messages[0].content == T("agent.jira_agent.messages.invalid_filter")


@pytest.mark.asyncio
async def test_the_answer_reads_every_ticket_on_the_capped_connection_and_streams_what_it_stores(
    platform: dict[str, Any],
):
    platform["jira"] = _Jira(FakeJiraSession(tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(["- ALPHA-101 fixed.", "\n- ALPHA-102 fixed."])
    displayer = _displayer()
    thoughts = AsyncMock()
    displayer.display_thought = thoughts

    completion = await _answer(_config(), displayer=displayer)

    assert isinstance(completion, Conversation.CompleteRequest)
    assert completion.stop is None
    assert completion.answer.output_messages[0].content == "- ALPHA-101 fixed.\n- ALPHA-102 fixed."
    assert platform["jira"].connections[0].max_tickets == 300
    assert platform["jira"].session.searched == [[FILTER, 'fixVersion = "2.0"']]
    sent = platform["model"].prompts[0][0].content
    assert "2 tickets match the request" in sent
    assert '<TICKET key="ALPHA-102"' in sent
    assert all(message.role != MessageRole.SYSTEM for message in completion.answer.input_messages)
    assert "Read 2 tickets from Jira." in [call.args[0] for call in thoughts.await_args_list]


@pytest.mark.asyncio
@pytest.mark.parametrize("schema", [None, {"name": "notes", "json_schema": {"type": "object"}}])
async def test_the_answer_model_is_told_which_ticket_is_not_done(platform: dict[str, Any], schema: dict | None):
    """Release notes for 4.0 described ALPHA-231, a bug still in progress, as fixed."""
    tickets = [
        TICKETS[0].model_copy(
            update={"key": key, "fix_versions": ["4.0"], "status": status, "status_category": category}
        )
        for key, status, category in (
            ("ALPHA-230", "Done", "done"),
            ("ALPHA-231", "In Progress", "indeterminate"),
            ("ALPHA-236", "Done", "done"),
        )
    ]
    platform["jira"] = _Jira(FakeJiraSession(tickets=tickets))
    platform["model"] = RecordingAnswerModel(['{"notes": []}'])
    query = JiraQueryWrittenEvent(condition='fixVersion = "4.0"', source=JqlSource.GENERATED, attempts=1)
    run_context = MagicMock(get=AsyncMock(return_value=schema), set=AsyncMock())

    await JiraAgent().answer_step(query, _contextualized(), _config(), run_context, _displayer(), T, user=fake_user())

    sent = platform["model"].prompts[0][0].content
    marked = [line for line in sent.splitlines() if line.startswith("<TICKET") and 'done="no"' in line]
    assert [line.split('"')[1] for line in marked] == ["ALPHA-231"]
    assert "Jira does not count 1 of these 3 tickets as done (status category not Done; by type: Bug 1)" in sent


@pytest.mark.asyncio
@pytest.mark.parametrize(("mandatory_filter", "key"), [(FILTER, "no_matches_filtered"), ("", "no_matches")])
async def test_no_matches_names_the_scope(platform: dict[str, Any], mandatory_filter: str, key: str):
    platform["jira"] = _Jira(FakeJiraSession(tickets=[]))

    refusal = _refusal(await _answer(_config(mandatory_filter=mandatory_filter)))

    assert refusal.reason == RefusalReason.NO_MATCHES
    assert refusal.output_messages[0].content == T(f"agent.jira_agent.messages.{key}", projects="ALPHA")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("condition", "key"),
    [
        ('text ~ "invoice*"', "no_matches_words"),
        ('fixVersion = "4.0" AND text ~ "invoice*"', "no_matches_words_restricted"),
    ],
)
async def test_no_matches_after_a_word_search_says_which_words_were_searched(
    platform: dict[str, Any], condition: str, key: str
):
    platform["jira"] = _Jira(FakeJiraSession(tickets=[]))
    query = JiraQueryWrittenEvent(condition=condition, source=JqlSource.GENERATED, attempts=1)
    run_context = MagicMock(get=AsyncMock(return_value=None), set=AsyncMock())

    refusal = _refusal(
        await JiraAgent().answer_step(
            query, _contextualized(), _config(), run_context, _displayer(), T, user=fake_user()
        )
    )

    hint = T(f"agent.jira_agent.messages.{key}", words='"invoice"')
    assert refusal.output_messages[0].content.endswith(hint)


@pytest.mark.asyncio
async def test_more_tickets_than_the_cap_are_refused(platform: dict[str, Any]):
    platform["jira"] = _Jira(error=JiraTooManyTicketsError(300, 512))

    refusal = _refusal(await _answer(_config()))

    assert refusal.reason == RefusalReason.TOO_MANY_RESULTS
    assert "300" in refusal.output_messages[0].content


@pytest.mark.asyncio
async def test_a_selection_over_budget_is_refused_before_the_model_is_called(platform: dict[str, Any]):
    long_tickets = [ticket.model_copy(update={"description": "A long description. " * 150}) for ticket in TICKETS]
    platform["jira"] = _Jira(FakeJiraSession(tickets=long_tickets))
    platform["model"] = RecordingAnswerModel(["never"])

    refusal = _refusal(await _answer(_config(number_of_input_tokens=1100)))

    assert refusal.reason == RefusalReason.SELECTION_TOO_LARGE
    assert "ALPHA-101" in refusal.output_messages[0].content
    assert platform["model"].prompts == []


@pytest.mark.asyncio
async def test_a_json_caller_gets_the_refusal_unchanged_with_its_reason():
    refusal = RefusalStopEvent(reason=RefusalReason.NO_MATCHES, chat_model_name="JiraAgent")
    request = Conversation.complete(answer=LLMEvent(), stop=refusal)
    run_context = MagicMock(get=AsyncMock(return_value={"name": "notes", "json_schema": {"type": "object"}}))

    with patch(f"{CONVERSATION_MODULE}.generate_follow_up_questions", new=AsyncMock()) as follow_ups:
        stop = await Conversation.complete_conversation_step(
            JiraAgent(), request, _config(), run_context, AsyncMock(), T
        )

    assert isinstance(stop, RefusalStopEvent)
    assert stop.event_id == refusal.event_id
    assert stop.reason == RefusalReason.NO_MATCHES
    follow_ups.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_json_answer_cut_off_at_the_output_limit_ends_the_run_as_a_refusal_without_a_correction(
    platform: dict[str, Any],
):
    """A correction asked to make the cut-off JSON valid could return it with tickets left out, which a caller cannot
    tell from a complete answer: the OpenAI-compatible API sends only the validated JSON, with finish_reason stop."""
    platform["jira"] = _Jira(FakeJiraSession(tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(['{"notes": ["ALPHA-101 fixed", "ALPHA-10'], "length")
    schema = {"name": "notes", "json_schema": {"type": "object"}}
    run_context = MagicMock(get=AsyncMock(return_value=schema), set=AsyncMock())
    displayer = _displayer()
    query = JiraQueryWrittenEvent(condition='fixVersion = "2.0"', source=JqlSource.GENERATED, attempts=1)

    completion = await JiraAgent().answer_step(
        query, _contextualized(), _config(), run_context, displayer, T, user=fake_user()
    )
    corrections = AsyncMock()
    platform["model"] = Mock(achat=corrections)
    with patch(f"{CONVERSATION_MODULE}.generate_follow_up_questions", new=AsyncMock()) as follow_ups:
        stop = await Conversation.complete_conversation_step(
            JiraAgent(), completion, _config(), run_context, AsyncMock(), T
        )

    sentence = T("agent.jira_agent.messages.json_cut_short")
    assert isinstance(stop, RefusalStopEvent)
    assert stop.reason == RefusalReason.SELECTION_TOO_LARGE
    assert stop.output_messages[0].content == sentence
    assert stop.structured_output is None
    assert stop.notes == []
    corrections.assert_not_awaited()
    follow_ups.assert_not_awaited()
    assert _chunks(displayer) == f'{{"notes": ["ALPHA-101 fixed", "ALPHA-10\n\n{sentence}'
    assert _notices(displayer) == []
    run_context.set.assert_not_awaited()


NARROWED = JiraQueryNote(kind="narrowed", field="issuetype", values=["Feature"], used=["Bug"])
NARROWED_SENTENCE = "Jira does not know the issuetype Feature, so the query kept only Bug: it does not cover Feature."


@pytest.mark.asyncio
async def test_whole_json_padded_up_to_the_output_limit_reaches_the_caller_once_and_unchanged(
    platform: dict[str, Any],
):
    """Some models pad a finished answer with blank lines until the limit; refusing it would refuse a whole answer,
    and an `answer_cut_short` notice would call a whole answer incomplete. Only the query's note is shown."""
    platform["jira"] = _Jira(FakeJiraSession(tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(['{"notes": ["ALPHA-101 fixed"]}', "\n   \n  "], "length")
    schema = {
        "name": "notes",
        "json_schema": {"type": "object", "properties": {"notes": {"type": "array"}}, "required": ["notes"]},
    }
    run_context = MagicMock(get=AsyncMock(return_value=schema), set=AsyncMock())
    displayer = _displayer()
    query = JiraQueryWrittenEvent(
        condition='fixVersion = "2.0"', source=JqlSource.GENERATED, attempts=1, notes=[NARROWED]
    )

    completion = await JiraAgent().answer_step(
        query, _contextualized(), _config(), run_context, displayer, T, user=fake_user()
    )
    corrections = AsyncMock()
    platform["model"] = Mock(achat=corrections, astructured_predict=corrections)
    with patch(f"{CONVERSATION_MODULE}.generate_follow_up_questions", new=AsyncMock()) as follow_ups:
        stop = await Conversation.complete_conversation_step(
            JiraAgent(), completion, _config(), run_context, AsyncMock(), T
        )

    assert type(stop) is LLMStopEvent
    assert stop.structured_output == {"notes": ["ALPHA-101 fixed"]}
    assert stop.notes == [NARROWED_SENTENCE]
    assert stop.answer_text() == '{"notes": ["ALPHA-101 fixed"]}'
    corrections.assert_not_awaited()
    follow_ups.assert_not_awaited()
    assert _chunks(displayer) == '{"notes": ["ALPHA-101 fixed"]}\n   \n  '
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]


@pytest.mark.asyncio
async def test_a_json_answer_cut_off_at_the_output_limit_shows_the_query_notes_beside_its_refusal(
    platform: dict[str, Any],
):
    """Without the notes, a refusal asking for fewer tickets would read as covering every issue type the user named.
    As on every noted refusal, the sentence is the answer and the notes are notices, kept on the stop for a caller."""
    platform["jira"] = _Jira(FakeJiraSession(tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(['{"notes": ["ALPHA-101 fixed", "ALPHA-10'], "length")
    run_context = MagicMock(get=AsyncMock(return_value={"name": "notes", "json_schema": {"type": "object"}}))
    displayer = _displayer()
    query = JiraQueryWrittenEvent(
        condition='fixVersion = "2.0"', source=JqlSource.GENERATED, attempts=1, notes=[NARROWED]
    )

    completion = await JiraAgent().answer_step(
        query, _contextualized(), _config(), run_context, displayer, T, user=fake_user()
    )

    refusal = _refusal(completion)
    sentence = T("agent.jira_agent.messages.json_cut_short")
    assert refusal.reason == RefusalReason.SELECTION_TOO_LARGE
    assert refusal.output_messages[0].content == sentence
    assert refusal.notes == [NARROWED_SENTENCE]
    assert _chunks(displayer).endswith(f"\n\n{sentence}")
    assert NARROWED_SENTENCE not in _chunks(displayer)
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]


@pytest.mark.asyncio
async def test_a_plain_answer_with_no_text_at_the_output_limit_is_refused_with_the_query_notes_beside_it(
    platform: dict[str, Any],
):
    """A reasoning model can use the whole limit thinking. A blank answer would reach every client that reads only
    the text as a successful empty reply, so the turn ends as a refusal whose sentence is the stored answer; the
    query's note stays a notice, and no `answer_cut_short` notice calls a missing answer incomplete."""
    platform["jira"] = _Jira(FakeJiraSession(tickets=TICKETS))
    platform["model"] = RecordingAnswerModel([], "length")
    run_context = MagicMock(get=AsyncMock(return_value=None))
    displayer = _displayer()
    query = JiraQueryWrittenEvent(
        condition='fixVersion = "2.0"', source=JqlSource.GENERATED, attempts=1, notes=[NARROWED]
    )

    completion = await JiraAgent().answer_step(
        query, _contextualized(), _config(), run_context, displayer, T, user=fake_user()
    )

    refusal = _refusal(completion)
    sentence = T("agent.jira_agent.messages.answer_cut_short_empty")
    assert refusal.reason == RefusalReason.SELECTION_TOO_LARGE
    assert [message.content for message in refusal.output_messages] == [sentence]
    assert refusal.notes == [NARROWED_SENTENCE]
    assert NARROWED_SENTENCE not in _chunks(displayer)
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]


@pytest.mark.asyncio
async def test_the_notes_travel_from_the_query_to_the_answer(platform: dict[str, Any]):
    platform["jira"] = _Jira(
        FakeJiraSession(
            versions=VERSIONS,
            tickets=TICKETS,
            rejected={
                'issuetype in ("Feature", "Bug")': ["The value 'Feature' does not exist for the field 'issuetype'."]
            },
        )
    )
    platform["model"] = ScriptedQueryModel(
        JqlReading(condition='issuetype in ("Feature", "Bug")', source=JqlSource.GENERATED),
        JqlReading(condition='issuetype = "Bug"', source=JqlSource.GENERATED),
    )

    written = await _write(_config(), request="Features and bugs")
    assert written.notes == [NARROWED]
    platform["model"] = RecordingAnswerModel(["- ALPHA-101 fixed."])
    displayer = _displayer()
    completion = await _answer(_config(), written.condition, displayer=displayer, notes=written.notes)

    assert isinstance(completion.stop, LLMStopEvent)
    assert completion.stop.notes == [NARROWED_SENTENCE]
    assert completion.answer.output_messages[-1].content == completion.stop.output_messages[-1].content
    assert completion.stop.output_messages[-1].content == _chunks(displayer) == "- ALPHA-101 fixed."
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]
    assert "the query kept only Bug; it does not cover Feature." in (platform["model"].prompts[0][0].content or "")


@pytest.mark.asyncio
async def test_a_json_caller_gets_the_notes_as_notices_and_on_the_stop_never_in_the_json(platform: dict[str, Any]):
    platform["jira"] = _Jira(FakeJiraSession(versions=VERSIONS, tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(['{"count": 2}'])
    displayer = _displayer()
    run_context = MagicMock(get=AsyncMock(return_value=None), set=AsyncMock())
    schema = ResponseSchema(name="count", json_schema={"type": "object"})
    query = JiraQueryWrittenEvent(
        condition='fixVersion = "2.0"', source=JqlSource.GENERATED, attempts=1, notes=[NARROWED]
    )

    with patch(f"{AGENT_MODULE}.RequestedResponseSchema.of", new=AsyncMock(return_value=schema)):
        completion = await JiraAgent().answer_step(
            query, _contextualized(), _config(), run_context, displayer, T, user=fake_user()
        )

    assert completion.stop.output_messages[-1].content == _chunks(displayer) == '{"count": 2}'
    assert completion.stop.notes == [NARROWED_SENTENCE]
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]


@pytest.mark.asyncio
async def test_an_answer_without_notes_ends_on_a_plain_stop_as_before(platform: dict[str, Any]):
    platform["jira"] = _Jira(FakeJiraSession(versions=VERSIONS, tickets=TICKETS))
    platform["model"] = RecordingAnswerModel(["- ALPHA-101 fixed."])
    displayer = _displayer()

    completion = await _answer(_config(), displayer=displayer)

    assert completion.stop is None
    assert _notices(displayer) == []


def test_the_agent_still_answers_in_a_callers_json_schema():
    assert JiraAgent.supports_response_schema()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("session", "error", "window", "reason"),
    [
        (FakeJiraSession(tickets=[]), None, None, RefusalReason.NO_MATCHES),
        (None, JiraTooManyTicketsError(300, 512), None, RefusalReason.TOO_MANY_RESULTS),
        (
            FakeJiraSession(
                tickets=[ticket.model_copy(update={"description": "A long description. " * 150}) for ticket in TICKETS]
            ),
            None,
            1100,
            RefusalReason.SELECTION_TOO_LARGE,
        ),
    ],
    ids=["no matches", "too many tickets", "selection too large"],
)
async def test_a_refusal_about_what_the_query_selected_says_how_it_read_the_request(
    platform: dict[str, Any],
    session: FakeJiraSession | None,
    error: JiraError | None,
    window: int | None,
    reason: RefusalReason,
):
    platform["jira"] = _Jira(session, error)
    platform["model"] = RecordingAnswerModel(["never"])

    displayer = _displayer()
    refusal = _refusal(await _answer(_config(number_of_input_tokens=window), displayer=displayer, notes=[NARROWED]))

    assert refusal.reason == reason
    assert refusal.notes == [NARROWED_SENTENCE]
    assert refusal.output_messages[0].content == _chunks(displayer)
    assert NARROWED_SENTENCE not in refusal.output_messages[0].content
    assert _notices(displayer) == [(NoticeKind.QUERY_READING, NARROWED_SENTENCE)]


@pytest.mark.asyncio
async def test_an_invalid_query_refusal_gets_no_note(platform: dict[str, Any]):
    platform["jira"] = _Jira(error=JiraInvalidQueryError(["Jira cannot run it."], clause_index=1))

    displayer = _displayer()
    refusal = _refusal(await _answer(_config(), displayer=displayer, notes=[NARROWED]))

    assert refusal.reason == RefusalReason.INVALID_QUERY
    assert refusal.output_messages[0].content == T("agent.jira_agent.messages.invalid_query")
    assert refusal.notes == []
    assert _notices(displayer) == []
