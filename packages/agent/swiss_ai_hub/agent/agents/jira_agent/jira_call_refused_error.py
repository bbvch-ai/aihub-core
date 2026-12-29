from typing import Annotated, Self

from swiss_ai_hub.core.events.agent import RefusalReason

from swiss_ai_hub.agent.agents.jira_agent.jira_error_reply import JiraErrorReply


class JiraCallRefusedError(ValueError):
    """A tool call that gets no number and no list. The message is written for the loop's model and says how to ask
    instead; the reason tells the end of the turn what kind of failure it was."""

    def __init__(
        self,
        message: Annotated[str, "What the loop's model reads as the result of its call"],
        reason: Annotated[RefusalReason, "Why, for a turn that ends with nothing better"] = RefusalReason.INVALID_QUERY,
        user_sentence: Annotated[str, "What the user reads then, in their language; empty for the general one"] = "",
        always_said: Annotated[bool, "Whether they read it below an answer of the model too"] = False,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.user_sentence = user_sentence
        self.always_said = always_said

    @classmethod
    def from_reply(
        cls,
        reply: Annotated[JiraErrorReply, "What the query writer or Jira refused"],
        message: Annotated[str, "What the loop's model reads; empty for the same sentence"] = "",
    ) -> Self:
        """The user reads that sentence in any case: it names what was tried, which the model may leave out."""
        return cls(message or reply.message, reply.reason, reply.message, always_said=True)
