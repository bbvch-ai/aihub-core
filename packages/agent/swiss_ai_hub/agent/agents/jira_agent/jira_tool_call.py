import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

from swiss_ai_hub.core.jira import JiraError, JiraSearchSession, JiraTicketSearch

from swiss_ai_hub.agent.agents.jira_agent.jira_agent_config import JiraAgentConfig
from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_extra_fields import JiraExtraFields
from swiss_ai_hub.agent.agents.jira_agent.jira_loop_question import JiraLoopQuestion
from swiss_ai_hub.agent.agents.jira_agent.jira_name_search import JiraNameSearch
from swiss_ai_hub.agent.agents.jira_agent.jira_profile_filter import JiraProfileFilter, JiraSide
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
        self.asked = ""
        """What the call asks for, see `JiraCallRecord.asked`; empty until its arguments are read."""
        self.selects = False
        """Whether it is a call to find or count tickets, also when its arguments are refused."""
        self.typed: str | None = None
        """The name of the typed condition the call runs, also when it then fails: a condition that selects too many
        tickets was used."""
        self.names: list[JiraNameSearch] = []
        """What the call found for the name of who made a change, also when it is then refused."""
        self.unseen: JiraSide | None = None
        """The side the call was refused for, as the profile hides it."""

    async def run(
        self, work: Annotated[Callable[[], Awaitable[JiraToolResult]], "Reads the arguments and Jira"]
    ) -> str:
        """The one place with a broad catch: the shared loop would catch the failure anyway, but hand its raw text to
        the model and into an event, and the turn would end as if the call had been refused. A failing model call lands
        here. A cancelled task is no `Exception` and stays cancelled."""
        try:
            result = await work()
        except JiraCallRefusedError as refusal:
            result = JiraToolResult.refused(refusal)
        except JiraError as failure:
            logger.warning("A Jira tool call failed: %s", failure)
            result = JiraToolResult.failed(failure, self.t)
        except Exception:
            logger.exception("A Jira tool call broke off")
            result = JiraToolResult.broken_off(self.t)
        await JiraToolOutcomes.add(
            result.record.model_copy(
                update={
                    "typed": self.typed,
                    "asked": self.asked,
                    "names": self.names,
                    "selects": self.selects,
                    "unseen": self.unseen,
                }
            ),
            self.run_context,
        )
        return result.text

    async def question(self) -> JiraLoopQuestion:
        return await JiraLoopQuestion.load(self.run_context)

    async def profile(self) -> JiraProfileFilter:
        return await JiraProfileFilter.load(self.run_context)

    async def extra_fields(self) -> JiraExtraFields:
        return await JiraExtraFields.load(self.run_context)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[JiraSearchSession]:
        async with JiraTicketSearch.session(self.config.jira, self.config.projects()) as session:
            yield session
