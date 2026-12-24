import json
from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, ClassVar, Self

from llama_index.core.base.llms.types import ChatMessage, MessageRole, TextBlock
from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraInvalidQueryError, JiraSearchSession, JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.agents.jira_agent.jira_user_jql import JiraUserJql
from swiss_ai_hub.agent.capabilities.conversation.structured_answer import StructuredAnswer
from swiss_ai_hub.agent.context.run.run_context import RunContext


class JiraLoopQuestion(BaseModel):
    """What every tool call of a run must know about the question, since a tool gets no user message. One day for the
    whole answer: a run over midnight must not call a release overdue in one place and not in another."""

    KEY: ClassVar[str] = "jira_agent:question"

    model_config = ConfigDict(frozen=True)

    messages: Annotated[list[str], Field(description="The user's messages as written, newest first.")]
    typed: Annotated[JiraUserJql, Field(description="The JQL in them that Jira accepts.")]
    versions: Annotated[list[str], Field(description="The names of the projects' versions, no numbers of an answer.")]
    listed_releases: Annotated[list[str], Field(description="Those of them the prompt shows with their dates.")] = []
    today: Annotated[date, Field(description="In the time zone of the account's Jira profile.")]

    @classmethod
    async def of(
        cls,
        history: Annotated[Sequence[ChatMessage], "The conversation, the current message last"],
        session: Annotated[JiraSearchSession, "Accepts or refuses what reads as JQL"],
        versions: Annotated[Sequence[JiraVersion], "All versions of the permitted projects"],
    ) -> Self:
        messages = [message.content or "" for message in history if message.role == MessageRole.USER]
        candidates = JiraUserJql.candidates(messages)
        refused = [condition for condition in candidates if not await cls._is_accepted(condition, session)]
        today = datetime.now(session.time_zone).date()
        return cls(
            messages=messages[::-1],
            typed=JiraUserJql.of(messages, refused),
            versions=[version.name for version in versions],
            listed_releases=JiraReleaseLines.listed(versions, today),
            today=today,
        )

    @classmethod
    async def load(cls, run_context: Annotated[RunContext, "The run's context"]) -> Self:
        return cls.model_validate(await run_context.get(cls.KEY))

    async def keep(self, run_context: Annotated[RunContext, "The run's context"]) -> None:
        await run_context.set(self.KEY, self.model_dump(mode="json"))

    def conversation(
        self, history: Annotated[Sequence[ChatMessage], "The conversation, the current message last"]
    ) -> list[ChatMessage]:
        """The same with placeholders for typed JQL, in earlier answers too; a message without any stays as it is, with
        the pictures it may hold."""
        return [self._hidden(message) for message in history]

    async def show_typed_jql_in_kept_prompt(self, run_context: Annotated[RunContext, "The run's context"]) -> None:
        """An answer that misses the shape a caller asked for is corrected from the prompt the loop kept, and nothing
        puts the typed texts back there."""
        kept = await run_context.get(StructuredAnswer.PROMPT_KEY)
        if kept and self.typed.conditions:
            shown = self.typed.put_back(json.dumps(kept, ensure_ascii=False), as_json=True)
            await run_context.set(StructuredAnswer.PROMPT_KEY, json.loads(shown))

    def _hidden(self, message: ChatMessage) -> ChatMessage:
        hide = {MessageRole.USER: self.typed.hidden_in_message, MessageRole.ASSISTANT: self.typed.hidden_in_answer}
        text = message.content or ""
        if message.role not in hide or (hidden := hide[message.role](text)) == text:
            return message
        others = [block for block in message.blocks if not isinstance(block, TextBlock)]
        return ChatMessage(role=message.role, blocks=[TextBlock(text=hidden), *others])

    @staticmethod
    async def _is_accepted(condition: str, session: JiraSearchSession) -> bool:
        try:
            await session.check([condition])
        except JiraInvalidQueryError:
            return False
        return True
