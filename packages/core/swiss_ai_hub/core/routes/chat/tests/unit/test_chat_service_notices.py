"""A chat answer collects its run's notices beside the answer, once each: a delegated run may show the notice its
caller already showed."""

from swiss_ai_hub.core.events.agent.display.notice_event import NoticeEvent
from swiss_ai_hub.core.events.agent.display.notice_kind import NoticeKind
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
