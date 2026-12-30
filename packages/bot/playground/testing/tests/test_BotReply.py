from microsoft_agents.activity import Activity, Channels
from swiss_ai_hub.core.events.agent import NoticeEvent, NoticeKind, NoticeSeverity

from swiss_ai_hub.bot.bots.chat.bot_reply import BotReply
from swiss_ai_hub.bot.bots.chat.slack_notice_blocks import SLACK_MESSAGE_BLOCK_LIMIT, SLACK_SECTION_TEXT_LIMIT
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


def test_slack_escapes_markup_characters_in_the_answer_and_the_notices() -> None:
    notice = NoticeEvent(
        kind=NoticeKind.SKIPPED_KNOWLEDGE,
        severity=NoticeSeverity.WARNING,
        message="Not searched: <!channel>",
        items=["R&D <archive>"],
        hint="Ask <@U123> & co.",
    )

    activity = BotReply(text="Use a < b & c > d, see [the guide](https://example.com/?a=1&b=2).", notices=[notice])
    section, context = activity.activity_for(Channels.slack).channel_data["blocks"]

    assert section["text"]["text"] == ("Use a &lt; b &amp; c &gt; d, see <https://example.com/?a=1&amp;b=2|the guide>.")
    assert [element["text"] for element in context["elements"]] == [
        ":warning: *Not searched: &lt;!channel&gt;*",
        "• R&amp;D &lt;archive&gt;",
        "_Ask &lt;@U123&gt; &amp; co._",
    ]


def test_slack_answer_keeps_italics_headings_and_list_items_apart() -> None:
    answer = "## Leave\nThe *standard* plan, **not** the other.\n* first item\n* second item"

    activity = BotReply(text=answer, notices=[ANONYMISED_NOTICE]).activity_for(Channels.slack)

    assert activity.channel_data["blocks"][0]["text"]["text"] == (
        "*Leave*\nThe _standard_ plan, *not* the other.\n* first item\n* second item"
    )


def test_slack_answer_too_long_for_the_block_limit_still_fits_with_its_notices() -> None:
    answer = "\n".join("x" * (SLACK_SECTION_TEXT_LIMIT - 1) for _ in range(SLACK_MESSAGE_BLOCK_LIMIT))

    blocks = BotReply(text=answer, notices=[SKIPPED_NOTICE, ANONYMISED_NOTICE]).activity_for(Channels.slack)
    blocks = blocks.channel_data["blocks"]

    assert len(blocks) == SLACK_MESSAGE_BLOCK_LIMIT
    assert blocks[-2] == {"type": "divider"}
    assert SKIPPED_NOTICE.message in blocks[-1]["text"]["text"]
    assert ANONYMISED_NOTICE.message in blocks[-1]["text"]["text"]


def test_slack_answer_keeps_code_as_written_apart_from_escaping() -> None:
    answer = (
        "Run **this**:\n```python\n# load the config\nf(**a, **b)\nif x < 1: [x](y)\n```\n"
        "and call `g(**kw)` with *care*."
    )

    activity = BotReply(text=answer, notices=[ANONYMISED_NOTICE]).activity_for(Channels.slack)

    assert activity.channel_data["blocks"][0]["text"]["text"] == (
        "Run *this*:\n```python\n# load the config\nf(**a, **b)\nif x &lt; 1: [x](y)\n```\n"
        "and call `g(**kw)` with _care_."
    )


def test_slack_notice_with_a_long_item_list_stays_within_the_text_limit() -> None:
    labels = [f"Knowledge database / R&D collection {number:03}" for number in range(100)]
    notice = NoticeEvent(
        kind=NoticeKind.NO_ACCESSIBLE_KNOWLEDGE,
        message="You have no access to this knowledge.",
        items=labels,
        hint="Ask an administrator for access.",
    )

    blocks = BotReply(text="", notices=[notice]).activity_for(Channels.slack).channel_data["blocks"]

    _, items, hint = blocks[0]["elements"]
    *shown, left_out = items["text"].split("\n")
    assert len(items["text"]) <= SLACK_SECTION_TEXT_LIMIT
    assert shown == [f"• {label.replace('&', '&amp;')}" for label in labels[: len(shown)]]
    assert left_out == f"… +{len(labels) - len(shown)}"
    assert hint["text"] == "_Ask an administrator for access._"
