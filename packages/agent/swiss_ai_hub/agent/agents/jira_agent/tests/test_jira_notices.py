"""What the user must know about how a Jira answer came about is shown beside it, as notices in a fixed order, and
the same sentences come back for the stop event, where a calling agent reads them."""

from unittest.mock import AsyncMock, Mock

import pytest
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ChunkEvent, LLMEvent, Message, NoticeEvent, NoticeKind, NoticeSeverity
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_notices import JiraNotices
from swiss_ai_hub.agent.agents.jira_agent.jira_query_note import JiraQueryNote

T = LocaleHandler("en")
MESSAGES = "agent.jira_agent.messages"
INCOMPLETE = T(f"{MESSAGES}.incomplete")
HINT = T(f"{MESSAGES}.incomplete_hint")
UNREAD = T(f"{MESSAGES}.unread_fields")
DROPPED = JiraQueryNote(kind="clause_dropped", field="component", values=["Milvus"])
PROJECT = JiraQueryNote(kind="value_is_project", field="component", values=["aihub-core"], used=["GHC"])
TYPES = JiraQueryNote(kind="issue_type_read", field="issuetype", values=["Bug"], used=["Bug"])


class _Display:
    def __init__(self) -> None:
        self.publisher = AsyncMock()
        topics = Mock()
        topics.get_subject_for_display_event_in_thread.return_value = "agent.test.display"
        self.displayer = EventDisplayer(publisher=self.publisher, topic_manager=topics)

    @property
    def events(self) -> list[object]:
        return [call.args[0] for call in self.publisher.publish_event.call_args_list]

    @property
    def notices(self) -> list[NoticeEvent]:
        return [event for event in self.events if isinstance(event, NoticeEvent)]


def _answer(text: str, finish_reason: str = "stop") -> LLMEvent:
    return LLMEvent(
        output_messages=[Message.from_string(role="assistant", content=text)],
        chat_model_name="m",
        finish_reason=finish_reason,
    )


@pytest.mark.asyncio
async def test_the_cut_off_notice_comes_first_then_the_notes_then_the_unread_fields():
    display = _Display()

    sentences = await JiraNotices.answer(
        _answer("- MIL-89", "length"), "Who reported MIL-89?", [DROPPED, PROJECT], display.displayer, T
    )

    assert [notice.kind for notice in display.notices] == [
        NoticeKind.ANSWER_CUT_SHORT,
        NoticeKind.QUERY_READING,
        NoticeKind.QUERY_READING,
        NoticeKind.FIELDS_NOT_READ,
    ]
    assert sentences == [f"{INCOMPLETE} {HINT}", DROPPED.sentence(T), PROJECT.sentence(T), UNREAD]
    assert not any(isinstance(event, ChunkEvent) for event in display.events)


@pytest.mark.asyncio
async def test_each_notice_has_its_message_severity_and_hint():
    display = _Display()

    await JiraNotices.answer(
        _answer("- MIL-89", "length"), "Who reported MIL-89?", [DROPPED, PROJECT, TYPES], display.displayer, T
    )

    assert [(notice.message, notice.severity, notice.hint) for notice in display.notices] == [
        (INCOMPLETE, NoticeSeverity.WARNING, HINT),
        (DROPPED.sentence(T), NoticeSeverity.WARNING, None),
        (PROJECT.sentence(T), NoticeSeverity.INFO, None),
        (TYPES.sentence(T), NoticeSeverity.WARNING, None),
        (UNREAD, NoticeSeverity.INFO, None),
    ]


@pytest.mark.asyncio
async def test_an_empty_answer_cut_short_shows_only_that_it_was_cut_short():
    display = _Display()

    sentences = await JiraNotices.answer(_answer("", "length"), "Release notes for 2.0", [], display.displayer, T)

    assert [notice.kind for notice in display.notices] == [NoticeKind.ANSWER_CUT_SHORT]
    assert sentences == [f"{INCOMPLETE} {HINT}"]


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ['{"notes": ["ALPHA-101 fixed"]}\n\n  ', ""])
async def test_a_json_answer_at_the_output_limit_is_not_called_incomplete(text: str):
    """The writer refuses JSON the limit cut off, so one handed on is whole, or empty and left to the correction."""
    display = _Display()

    sentences = await JiraNotices.answer(
        _answer(text, "length"), "Release notes for 2.0", [DROPPED], display.displayer, T, json_answer=True
    )

    assert [notice.kind for notice in display.notices] == [NoticeKind.QUERY_READING]
    assert sentences == [DROPPED.sentence(T)]


@pytest.mark.asyncio
async def test_a_complete_answer_to_a_plain_request_shows_no_notice():
    display = _Display()

    sentences = await JiraNotices.answer(_answer("- ALPHA-101"), "Release notes for 2.0", [], display.displayer, T)

    assert sentences == []
    assert display.notices == []


@pytest.mark.asyncio
async def test_a_refusal_shows_only_the_notes_on_the_query():
    display = _Display()

    sentences = await JiraNotices.query([DROPPED], display.displayer, T)

    assert sentences == [DROPPED.sentence(T)]
    assert [(notice.kind, notice.message) for notice in display.notices] == [
        (NoticeKind.QUERY_READING, DROPPED.sentence(T))
    ]


@pytest.mark.parametrize(
    ("kind", "severity"),
    [
        ("clause_dropped", NoticeSeverity.WARNING),
        ("narrowed", NoticeSeverity.WARNING),
        ("field_missing", NoticeSeverity.WARNING),
        ("value_replaced", NoticeSeverity.WARNING),
        ("value_moved", NoticeSeverity.WARNING),
        ("issue_type_read", NoticeSeverity.WARNING),
        ("project_word", NoticeSeverity.INFO),
        ("value_is_project", NoticeSeverity.INFO),
        ("exclusion_dropped", NoticeSeverity.INFO),
    ],
)
def test_a_note_warns_when_the_query_selects_other_tickets_than_the_words_asked_for(
    kind: str, severity: NoticeSeverity
):
    assert JiraQueryNote(kind=kind, field="component", values=["X"]).severity is severity
