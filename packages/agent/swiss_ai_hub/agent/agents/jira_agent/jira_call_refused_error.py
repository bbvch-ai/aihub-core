from typing import Annotated

from swiss_ai_hub.core.events.agent import RefusalReason


class JiraCallRefusedError(ValueError):
    """A tool call that gets no number and no list. The message is written for the loop's model and says how to ask
    instead; the reason tells the end of the turn what kind of failure it was."""

    def __init__(
        self,
        message: Annotated[str, "What the loop's model reads as the result of its call"],
        reason: Annotated[RefusalReason, "Why, for a turn that ends with nothing better"] = RefusalReason.INVALID_QUERY,
        user_sentence: Annotated[str, "What the user reads then, in their language; empty for the general one"] = "",
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.user_sentence = user_sentence
