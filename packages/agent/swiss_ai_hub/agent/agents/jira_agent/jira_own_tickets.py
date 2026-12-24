import logging
import re
from collections.abc import Sequence
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.generative_ai import LLMConfig, ReasoningFreeChat

logger = logging.getLogger(__name__)

_WORDS = frozenset(
    """me my mine myself
    ich mir mich mein meine meiner meines meinem meinen
    je j moi mon ma mes mien mienne miens miennes
    io mi mio mia miei mie""".split()
)
_ACCOUNT_WORDS = _WORDS | {"i", "current", "user", "currentuser"}
_LETTERS = re.compile(r"[^\W\d_]+")


class JiraOwnTickets:
    """Notices "my tickets". Nobody knows who the user is in Jira, and a model answered with everybody's tickets, or
    looked for a person called "me"."""

    MOST_TOKENS: ClassVar[int] = 1024
    QUESTION: ClassVar[
        str
    ] = """Does the user ask about their own tickets, such as tickets assigned to them or created by them, without having given their own name in this conversation?

{earlier}The user's message:
<message>
{message}
</message>

Answer with one word: yes or no."""  # noqa: E501
    EARLIER: ClassVar[str] = """The conversation before it:
<conversation>
{turns}
</conversation>

"""

    @classmethod
    async def are_asked_for(
        cls,
        history: Annotated[Sequence[ChatMessage], "The conversation, the current message last"],
        config: Annotated[LLMConfig, "The profile's model"],
        displayer: Annotated[EventDisplayer, "Where the cost is reported"],
        user: Annotated[UserIdentity | None, "Whose budget pays"],
    ) -> bool:
        """A word list alone cannot tell "my tickets" from "tell me", so the model is asked, but only for a message
        with such a word. An unclear answer counts as no: the tools still refuse "me" as a name."""
        message = history[-1].content or ""
        if not cls.speaks_of_oneself(message):
            return False
        async with config.cost_reporting_llm(displayer, user=user) as llm:
            llm.max_tokens = cls.MOST_TOKENS
            question = ChatMessage(role=MessageRole.USER, content=cls._question(history[:-1], message))
            reply = ((await ReasoningFreeChat.achat(llm, [question])).message.content or "").strip()
        first = next(iter(_LETTERS.findall(reply)), "").lower()
        if first not in ("yes", "no"):
            logger.warning("Whether the user asks about their own tickets got no clear answer: %r", reply[:300])
        return first == "yes"

    @staticmethod
    def speaks_of_oneself(message: Annotated[str, "What the user wrote"]) -> bool:
        """A single I counts only as a capital: in Italian "i" is an article."""
        return any(word.lower() in _WORDS or word == "I" for word in _LETTERS.findall(message))

    @staticmethod
    def is_nobody(name: Annotated[str, "A person a tool is asked for"]) -> bool:
        """Only first-person words, or "current user". A full name such as "My Nguyen" is somebody."""
        words = [word.lower() for word in _LETTERS.findall(name)]
        return bool(words) and all(word in _ACCOUNT_WORDS for word in words)

    @classmethod
    def _question(cls, earlier: Sequence[ChatMessage], message: str) -> str:
        turns = "\n".join(f"{turn.role.value}: {turn.content}" for turn in earlier if turn.content)
        return cls.QUESTION.format(message=message, earlier=cls.EARLIER.format(turns=turns) if turns else "")
