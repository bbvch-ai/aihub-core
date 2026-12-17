import logging
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import LLMEvent, Message, RefusalStopEvent

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.capabilities.conversation.conversation import Conversation

logger = logging.getLogger(__name__)


class JiraAgentReply:
    """Ends a turn that has no answer on the sentence the user read, as a refusal a calling program can act on."""

    @staticmethod
    async def refuse(
        reply: Annotated[JiraErrorReply, "Why there is no answer"],
        history: Annotated[list[ChatMessage], "The conversation the turn continues"],
        displayer: Annotated[EventDisplayer, "Where the sentence is shown"],
        model_name: Annotated[str, "Who the sentence is attributed to"],
    ) -> Conversation.CompleteRequest:
        """A bare stop event reaches chat clients as an empty message, so the sentence is streamed first. Jira's own
        words go to the log only: every chat user can open a run's thoughts."""
        if reply.detail:
            logger.warning("The Jira read ended without an answer (%s): %s", reply.reason, reply.detail)
        await displayer.display_chunk(reply.message, model_name=model_name)
        output_messages = [Message.from_string(role="assistant", content=reply.message, name=model_name)]
        answer = LLMEvent(
            input_messages=[Message.from_llama_index(message) for message in history],
            output_messages=output_messages,
            chat_model_name=model_name,
        )
        stop = RefusalStopEvent(reason=reply.reason, output_messages=output_messages, chat_model_name=model_name)
        return Conversation.complete(answer=answer, stop=stop)
