"""A chat answer collects its run's notices beside the answer, once each: a delegated run may show the notice its
caller already showed."""

from swiss_ai_hub.core.events.agent.control.stop.refusal_reason import RefusalReason
from swiss_ai_hub.core.events.agent.control.stop.refusal_stop_event import RefusalStopEvent
from swiss_ai_hub.core.events.agent.display.chunk_event import ChunkEvent
from swiss_ai_hub.core.events.agent.display.notice_event import NoticeEvent
from swiss_ai_hub.core.events.agent.display.notice_kind import NoticeKind
from swiss_ai_hub.core.events.agent.display.notice_severity import NoticeSeverity
from swiss_ai_hub.core.events.agent.semantic.llm.llm_stop_event import LLMStopEvent
from swiss_ai_hub.core.events.agent.semantic.llm.message import Message
from swiss_ai_hub.core.routes.chat.chat_service import ChatService


def _notice(items: list[str]) -> NoticeEvent:
    return NoticeEvent(kind=NoticeKind.SKIPPED_KNOWLEDGE, message="Not searched:", items=items)


def test_the_same_notice_is_kept_once():
    notices: list[NoticeEvent] = []

    ChatService.collect_notice(notices, _notice(["HR / Salaries"]))
    ChatService.collect_notice(notices, _notice(["HR / Salaries"]))

    assert len(notices) == 1


def test_notices_about_other_resources_are_all_kept():
    notices: list[NoticeEvent] = []

    ChatService.collect_notice(notices, _notice(["HR / Salaries"]))
    ChatService.collect_notice(notices, _notice(["Finance / Budgets"]))

    assert [notice.items for notice in notices] == [["HR / Salaries"], ["Finance / Budgets"]]


NOTE = "The query read “defects” as the issue type Bug."


def _jira_notice() -> NoticeEvent:
    return NoticeEvent(kind=NoticeKind.QUERY_READING, severity=NoticeSeverity.WARNING, message=NOTE)


def test_the_notes_a_stop_keeps_for_a_calling_agent_never_reach_the_answer():
    stop = LLMStopEvent(output_messages=[Message.from_string(role="assistant", content="Three bugs.")], notes=[NOTE])

    content = ChatService.build_json_response_content([ChunkEvent(content="Three bugs.")], stop).content

    assert content == "Three bugs."
    assert ChatService.missing_suffix("Three bugs.", "Three bugs.") == ""


def test_a_refusal_with_notes_answers_with_its_sentence_and_shows_the_notes_apart():
    sentence = "No ALPHA ticket matches the request."
    refusal = RefusalStopEvent(
        reason=RefusalReason.NO_MATCHES,
        output_messages=[Message.from_string(role="assistant", content=sentence)],
        notes=[NOTE],
    )
    notices: list[NoticeEvent] = []

    ChatService.collect_notice(notices, _jira_notice())
    content = ChatService.build_json_response_content([ChunkEvent(content=sentence)], refusal).content

    assert content == sentence
    assert [notice.message for notice in notices] == [NOTE]
