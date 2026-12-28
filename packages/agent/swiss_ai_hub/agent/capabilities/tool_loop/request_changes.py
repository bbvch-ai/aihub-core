from swiss_ai_hub.core.events.agent import Message, TextContent

from swiss_ai_hub.agent.context.run.run_context import RunContext


class RequestChanges:
    """What the user changed about the request while a tool call was asking them, such as in a form.

    The conversation ends with the user's message as first written. Told of a change only in the tool's result, models
    kept working on that message, so the loop adds the change to the message itself when it joins the call's result.
    A message of its own would become the conversation's last question, and the calls before it would be lost to the
    turns that follow and to condensing.
    """

    _KEY = "tool_loop:request_changes"

    @staticmethod
    async def note(tool_call_id: str, change: str, run_context: RunContext) -> None:
        """`change` speaks in the user's voice and language, since it becomes part of their message."""
        await run_context.update(RequestChanges._KEY, lambda changes: {**changes, tool_call_id: change}, {})

    @staticmethod
    async def noted(run_context: RunContext) -> dict[str, str]:
        """Every change of the run, by the call that asked for it."""
        return await run_context.get(RequestChanges._KEY, {})

    @staticmethod
    def into(messages: list[Message], changes: list[str]) -> list[Message]:
        """The conversation with the changes at the end of the user's last message, each once."""
        asked_at = max((index for index, message in enumerate(messages) if message.role == "user"), default=None)
        if asked_at is None:
            return messages
        asked = messages[asked_at]
        for change in changes:
            if change not in asked.content:
                contents = [*(asked.contents or []), TextContent(text=f"\n\n{change}")]
                asked = asked.model_copy(update={"contents": contents})
        return [*messages[:asked_at], asked, *messages[asked_at + 1 :]]
