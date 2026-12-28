from swiss_ai_hub.core.events.agent import Message, TextContent

from swiss_ai_hub.agent.capabilities.tool_loop.request_change import RequestChange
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
    async def note(tool_call_id: str, change: RequestChange, run_context: RunContext) -> None:
        stored = change.model_dump(mode="json")
        await run_context.update(RequestChanges._KEY, lambda changes: {**changes, tool_call_id: stored}, {})

    @staticmethod
    async def noted(run_context: RunContext) -> dict[str, RequestChange]:
        """Every change of the run, by the call that asked for it."""
        stored = await run_context.get(RequestChanges._KEY, {})
        return {tool_call_id: RequestChange.model_validate(change) for tool_call_id, change in stored.items()}

    @staticmethod
    def into(messages: list[Message], changes: list[str]) -> list[Message]:
        """The conversation with the changes at the end of the user's last message, each once. A change made again
        moves to the end, since the last one is what the user wants now. The thinking so far is dropped: it is about the
        old request, and Kimi trusted it over the change."""
        asked_at = max((index for index, message in enumerate(messages) if message.role == "user"), default=None)
        if asked_at is None:
            return messages
        if changes:
            messages = [message.model_copy(update={"reasoning_content": None}) for message in messages]
        asked = messages[asked_at]
        for change in changes:
            added = TextContent(text=f"\n\n{change}")
            contents = [*(part for part in asked.contents or [] if part != added), added]
            asked = asked.model_copy(update={"contents": contents})
        return [*messages[:asked_at], asked, *messages[asked_at + 1 :]]
