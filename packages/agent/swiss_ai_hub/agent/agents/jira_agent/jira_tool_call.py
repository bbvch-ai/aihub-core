import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from swiss_ai_hub.core.jira import JiraError, JiraSearchSession, JiraTicketSearch

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_outcomes import JiraToolOutcomes
from swiss_ai_hub.agent.agents.jira_agent.jira_tool_result import JiraToolResult
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext

logger = logging.getLogger(__name__)


class JiraToolCall:
    """One call of a Jira tool: what it may use, and that it ends as a text for the model with a record for the end of
    the turn, whatever happens."""

    def __init__(self, context: Annotated[ToolContext, "The run's config, user, display channel and storage"]) -> None:
        self.config: JiraAgentConfig = context.agent_config
        self.displayer = context.displayer
        self.t = context.t
        self.user = context.user
        self.run_context = context.run_context
        self.typed: str | None = None
        """The name of the typed condition the call runs, also when it then fails: a condition that selects too many
        tickets was used."""

    async def run(
        self, work: Annotated[Callable[[], Awaitable[JiraToolResult]], "Reads the arguments and Jira"]
    ) -> str:
        try:
            result = await work()
        except JiraCallRefusedError as refusal:
            result = JiraToolResult.refused(refusal)
        except JiraError as failure:
            logger.warning("A Jira tool call failed: %s", failure)
            result = JiraToolResult.failed(failure, self.t)
        await JiraToolOutcomes.add(result.record.model_copy(update={"typed": self.typed}), self.run_context)
        return result.text

    async def question(self) -> JiraLoopQuestion:
        return await JiraLoopQuestion.load(self.run_context)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[JiraSearchSession]:
        async with JiraTicketSearch.session(self.config.jira, self.config.projects()) as session:
            yield session
