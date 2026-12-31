from typing import Annotated

from microsoft_agents.activity import Activity, ActivityTypes, Channels, InputHints
from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import NoticeEvent

from swiss_ai_hub.bot.bots.chat.slack_notice_blocks import SlackNoticeBlocks
from swiss_ai_hub.bot.bots.chat.teams_notice_card import TeamsNoticeCard


class BotReply(BaseModel):
    """
    An answer and the notices of the run that produced it.

    Notices are kept out of the answer text, so neither the user nor the conversation history the agent reads next
    takes them for something the model said.
    """

    text: Annotated[str, Field(description="The answer, persisted to the conversation history.")]
    notices: Annotated[list[NoticeEvent], Field(description="Shown apart from the answer.")] = []

    def activity_for(self, channel_id: str) -> Activity | str:
        """A reply without notices stays the plain text it always was."""
        if not self.notices:
            return self.text
        if channel_id == Channels.slack:
            fallback = self.text or "\n".join(notice.message for notice in self.notices)
            return Activity(
                type=ActivityTypes.message,
                text=fallback,
                input_hint=InputHints.accepting_input,
                channel_data={"text": fallback, "blocks": SlackNoticeBlocks.blocks(self.text, self.notices)},
            )
        activity = Activity(
            type=ActivityTypes.message,
            input_hint=InputHints.accepting_input,
            attachments=[TeamsNoticeCard.attachment(self.notices)],
        )
        if self.text:
            activity.text = self.text
        return activity
