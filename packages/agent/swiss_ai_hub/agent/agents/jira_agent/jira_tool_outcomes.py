from typing import Annotated, ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_call_record import JiraCallRecord
from swiss_ai_hub.agent.context.run.run_context import RunContext


class JiraToolOutcomes(BaseModel):
    """What the tool calls of a run came to."""

    KEY: ClassVar[str] = "jira_agent:calls"

    model_config = ConfigDict(frozen=True)

    records: Annotated[list[JiraCallRecord], Field(description="One for each call, in the order they ended.")] = []

    @classmethod
    async def add(
        cls,
        record: Annotated[JiraCallRecord, "What a call came to"],
        run_context: Annotated[RunContext, "The run's context"],
    ) -> None:
        """In one step, since calls of one round run side by side."""
        stored = record.model_dump(mode="json")
        await run_context.update(cls.KEY, lambda records: [*records, stored], [])

    @classmethod
    async def load(cls, run_context: Annotated[RunContext, "The run's context"]) -> Self:
        return cls.model_validate({"records": await run_context.get(cls.KEY, [])})
