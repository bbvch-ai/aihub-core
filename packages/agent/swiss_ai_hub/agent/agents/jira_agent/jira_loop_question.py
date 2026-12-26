from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, ClassVar, Self
from zoneinfo import ZoneInfo

from llama_index.core.base.llms.types import ChatMessage, MessageRole
from pydantic import BaseModel, ConfigDict, Field
from swiss_ai_hub.core.jira import JiraVersion

from swiss_ai_hub.agent.agents.jira_agent.jira_release_lines import JiraReleaseLines
from swiss_ai_hub.agent.context.run.run_context import RunContext


class JiraLoopQuestion(BaseModel):
    """What every tool call of a run must know about the question, since a tool gets no user message. One day for the
    whole answer: a run over midnight must not call a release overdue in one place and not in another."""

    KEY: ClassVar[str] = "jira_agent:question"

    model_config = ConfigDict(frozen=True)

    messages: Annotated[list[str], Field(description="The user's messages as written, newest first.")]
    listed_releases: Annotated[list[str], Field(description="Those of them the prompt shows with their dates.")] = []
    today: Annotated[date, Field(description="In the time zone of the account's Jira profile.")]

    @classmethod
    def of(
        cls,
        history: Annotated[Sequence[ChatMessage], "The conversation, the current message last"],
        time_zone: Annotated[ZoneInfo, "Of the account's Jira profile"],
        versions: Annotated[Sequence[JiraVersion], "All versions of the permitted projects"],
    ) -> Self:
        messages = [message.content or "" for message in history if message.role == MessageRole.USER]
        today = datetime.now(time_zone).date()
        return cls(
            messages=messages[::-1],
            listed_releases=JiraReleaseLines.listed(versions, today),
            today=today,
        )

    @classmethod
    async def load(cls, run_context: Annotated[RunContext, "The run's context"]) -> Self:
        return cls.model_validate(await run_context.get(cls.KEY))

    async def keep(self, run_context: Annotated[RunContext, "The run's context"]) -> None:
        await run_context.set(self.KEY, self.model_dump(mode="json"))

    def holds(self, text: Annotated[str, "What the model says the user typed"]) -> bool:
        """Word for word, with other spaces and line breaks at most."""
        return any(" ".join(text.split()) in " ".join(message.split()) for message in self.messages)
