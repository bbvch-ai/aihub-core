import re
from collections.abc import Sequence
from typing import Annotated, ClassVar

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import RefusalReason
from swiss_ai_hub.core.generative_ai import LLMConfig, ReasoningFreeChat
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply
from swiss_ai_hub.agent.agents.jira_agent.jira_short_answer import JiraShortAnswer

_WORDS = frozenset(
    """me my mine myself
    ich mir mich mein meine meiner meines meinem meinen
    je j moi mon ma mes mien mienne miens miennes
    io mi mio mia miei mie""".split()
)
_ACCOUNT_WORDS = _WORDS | {"i", "current", "user", "currentuser"}
_LETTERS = re.compile(r"[^\W\d_]+")
_YES = re.compile(r"\b(?:yes|ja|oui|sì|si)\b", re.IGNORECASE)
# In "gave no name" and "non ha un nome" the word answers nothing: it counts only before a punctuation mark or an end.
_NO = re.compile(r"\b(?:no|nein|non)(?=[^\w\s-]|(?:\s*$))", re.IGNORECASE | re.MULTILINE)


class JiraOwnTickets:
    """Notices "my tickets". Nobody knows who the user is in Jira, and a model answered with everybody's tickets, or
    looked for a person called "me"."""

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
    async def refusal(
        cls,
        history: Annotated[Sequence[ChatMessage], "The conversation, the current message last"],
        config: Annotated[LLMConfig, "The profile's model"],
        displayer: Annotated[EventDisplayer, "Where the cost is reported"],
        user: Annotated[UserIdentity | None, "Whose budget pays"],
        t: Annotated[LocaleHandler, "Translations in the run's language"],
    ) -> JiraErrorReply | None:
        """A word list alone cannot tell "my tickets" from "tell me", so the model is asked, but only for a message
        with such a word. Everything but a clear no asks for the name: taken as a no, everybody's tickets could be
        given as the user's own."""
        message = history[-1].content or ""
        if not cls.speaks_of_oneself(message):
            return None
        question = ChatMessage(role=MessageRole.USER, content=cls._question(history[:-1], message))
        async with config.cost_reporting_llm(displayer, user=user) as llm:
            JiraShortAnswer.limit(llm)
            reply = (await ReasoningFreeChat.achat(llm, [question])).message.content or ""
        if _NO.search(reply) and not _YES.search(reply):
            return None
        return JiraErrorReply.of("own_name_needed", RefusalReason.UNKNOWN_VALUE, t)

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
