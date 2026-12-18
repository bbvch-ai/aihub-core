from microsoft_agents.activity import Activity, Channels
from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeKind, NoticeSeverity

from swiss_ai_hub.bot.bots.chat.bot_reply import BotReply
from swiss_ai_hub.bot.bots.chat.slack_notice_blocks import SLACK_SECTION_TEXT_LIMIT
from swiss_ai_hub.bot.bots.chat.teams_notice_card import ADAPTIVE_CARD_CONTENT_TYPE

ANSWER = "The **holiday policy** grants 25 days."
SKIPPED_NOTICE = NoticeEvent(
    kind=NoticeKind.SKIPPED_KNOWLEDGE,
    severity=NoticeSeverity.WARNING,
    message="Not searched, because you do not have access",
    items=["HR handbook", "Payroll"],
    hint="Ask an administrator for access.",
)
ANONYMISED_NOTICE = NoticeEvent(kind=NoticeKind.ANONYMISED, message="Personal data was anonymised")


def test_reply_without_notices_stays_plain_text() -> None:
    assert BotReply(text=ANSWER).activity_for(Channels.ms_teams) == ANSWER
    assert BotReply(text=ANSWER).activity_for(Channels.slack) == ANSWER


def test_teams_reply_puts_each_notice_in_its_own_card_container() -> None:
    activity = BotReply(text=ANSWER, notices=[SKIPPED_NOTICE, ANONYMISED_NOTICE]).activity_for(Channels.ms_teams)

    assert isinstance(activity, Activity)
    assert activity.text == ANSWER
    [attachment] = activity.attachments
    assert attachment.content_type == ADAPTIVE_CARD_CONTENT_TYPE
    warning, info = attachment.content["body"]
    assert warning["type"] == "Container"
    assert warning["style"] == "warning"
    assert info["style"] == "emphasis"
    message, items, hint = warning["items"]
    assert message == {"type": "TextBlock", "text": SKIPPED_NOTICE.message, "weight": "Bolder", "wrap": True}
    assert items["text"] == "- HR handbook\n- Payroll"
    assert hint["text"] == SKIPPED_NOTICE.hint
    assert hint["isSubtle"] is True
    assert hint["separator"] is True
    assert [block["text"] for block in info["items"]] == [ANONYMISED_NOTICE.message]


def test_teams_answer_text_holds_no_notice_text() -> None:
    activity = BotReply(text=ANSWER, notices=[SKIPPED_NOTICE]).activity_for(Channels.ms_teams)

    for notice_text in [SKIPPED_NOTICE.message, SKIPPED_NOTICE.hint, *SKIPPED_NOTICE.items]:
        assert notice_text not in activity.text


def test_slack_reply_puts_answer_in_a_section_and_each_notice_in_a_context_block() -> None:
    activity = BotReply(text=ANSWER, notices=[SKIPPED_NOTICE, ANONYMISED_NOTICE]).activity_for(Channels.slack)

    assert isinstance(activity, Activity)
    assert activity.text == ANSWER
    assert activity.channel_data["text"] == ANSWER
    section, warning, info = activity.channel_data["blocks"]
    assert section == {"type": "section", "text": {"type": "mrkdwn", "text": "The *holiday policy* grants 25 days."}}
    assert warning["type"] == "context"
    assert [element["text"] for element in warning["elements"]] == [
        f":warning: *{SKIPPED_NOTICE.message}*",
        "• HR handbook\n• Payroll",
        f"_{SKIPPED_NOTICE.hint}_",
    ]
    assert info["elements"] == [{"type": "mrkdwn", "text": f":information_source: *{ANONYMISED_NOTICE.message}*"}]
    for notice_text in [SKIPPED_NOTICE.message, SKIPPED_NOTICE.hint, *SKIPPED_NOTICE.items]:
        assert notice_text not in section["text"]["text"]
        assert notice_text not in activity.text


def test_slack_long_answer_is_split_into_sections_slack_accepts() -> None:
    answer = "\n".join(f"Line {number} " + "x" * 90 for number in range(100))

    activity = BotReply(text=answer, notices=[ANONYMISED_NOTICE]).activity_for(Channels.slack)

    sections = [block for block in activity.channel_data["blocks"] if block["type"] == "section"]
    assert len(sections) > 1
    assert all(len(section["text"]["text"]) <= SLACK_SECTION_TEXT_LIMIT for section in sections)
    assert "".join(section["text"]["text"] for section in sections) == answer


def test_notices_after_a_streamed_answer_come_without_answer_text() -> None:
    teams = BotReply(text="", notices=[SKIPPED_NOTICE]).activity_for(Channels.ms_teams)
    slack = BotReply(text="", notices=[SKIPPED_NOTICE]).activity_for(Channels.slack)

    assert not teams.text
    assert len(teams.attachments) == 1
    assert slack.text == SKIPPED_NOTICE.message
    assert [block["type"] for block in slack.channel_data["blocks"]] == ["context"]
