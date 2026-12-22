import logging
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import LLMEvent, LLMStopEvent, Message, RefusalStopEvent
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_notices import JiraNotices
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation

logger = logging.getLogger(__name__)


class JiraAgentReply:
    """Ends a turn on what the user read, as an answer or as a refusal a calling program can act on, keeping the
    notices shown beside it on the stop event for a calling agent."""

    @staticmethod
    def answered(
        answer: Annotated[LLMEvent, "The streamed answer"],
        notes: Annotated[list[str], "The sentences of the notices shown beside it"],
    ) -> Conversation.CompleteRequest:
        if not notes:
            return Conversation.complete(answer=answer)
        stop = LLMStopEvent.model_validate(answer.model_dump(exclude={"event_id", "created_at"}) | {"notes": notes})
        return Conversation.complete(answer=answer, stop=stop)

    @staticmethod
    async def refuse(
        reply: Annotated[JiraErrorReply, "Why there is no answer"],
        history: Annotated[list[ChatMessage], "The conversation the turn continues"],
        displayer: Annotated[EventDisplayer, "Where the sentence is shown"],
        model_name: Annotated[str, "Who the sentence is attributed to"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
        after_streamed_text: Annotated[bool, "Whether part of an answer was already streamed"] = False,
    ) -> Conversation.CompleteRequest:
        """A bare stop event reaches chat clients as an empty message, so the sentence is streamed first, set apart
        from any text already streamed, which the stop event does not keep; how the query read the request is shown
        beside it. Jira's own words go to the log only: every chat user can open a run's thoughts."""
        if reply.detail:
            logger.warning("The Jira read ended without an answer (%s): %s", reply.reason, reply.detail)
        shown = f"\n\n{reply.message}" if after_streamed_text else reply.message
        await displayer.display_chunk(shown, model_name=model_name)
        notes = await JiraNotices.query(reply.notes, displayer, t)
        output_messages = [Message.from_string(role="assistant", content=reply.message, name=model_name)]
        answer = LLMEvent(
            input_messages=[Message.from_llama_index(message) for message in history],
            output_messages=output_messages,
            chat_model_name=model_name,
        )
        stop = RefusalStopEvent(
            reason=reply.reason, output_messages=output_messages, chat_model_name=model_name, notes=notes
        )
        return Conversation.complete(answer=answer, stop=stop)
