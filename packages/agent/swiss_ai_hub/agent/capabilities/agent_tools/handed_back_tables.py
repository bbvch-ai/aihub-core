import logging

from botocore.exceptions import BotoCoreError, ClientError
from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import HandedBackTable, ToolResultEvent
from swiss_ai_hub.core.generative_ai import ExtractionFileStore
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.agent_tools.pending_agent_call import PendingAgentCall
from swiss_ai_hub.agent.capabilities.record_extraction.aggregatable_tables import AggregatableTables
from swiss_ai_hub.agent.capabilities.record_extraction.lost_tables import LostTables
from swiss_ai_hub.agent.capabilities.record_extraction.records_tool_result import RecordsToolResult
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext

logger = logging.getLogger(__name__)


class HandedBackTables:
    """
    A table an agent asked as a tool extracted, taken by the asking run as if it had extracted it itself.

    Its model reads the summary and the first rows, never the whole table as text, and may compute over every row with
    the aggregation tool; its user sees the preview and the file under the tool call, since the asked agent's own
    display is watched by no one. The reference alone names no one, so the table is taken only when it was stored for
    the asking user in their tenant.
    """

    @staticmethod
    async def result(
        handed: HandedBackTable,
        call: PendingAgentCall,
        *,
        user: UserIdentity | None,
        agent: Agent,
        agent_config: AgentConfig,
        run_context: RunContext,
        thread: ThreadContext,
        displayer: EventDisplayer,
        t: LocaleHandler,
    ) -> ToolResultEvent | None:
        """The tool call's result built from the table; None when the table is not this user's or the storage cannot
        say whose it is, so the answer text stands as it did before tables were handed back."""
        if user is None:
            return None
        try:
            owned = await ExtractionFileStore.owned_by(handed.file, user)
        except (BotoCoreError, ClientError):
            # The call is already taken from the pending ones, so failing here would leave it without a result and end
            # the run, while the answer text is still there to give.
            logger.warning(
                "[agent-tools] Could not check the owner of table %s handed back by %s; using its answer text",
                handed.extraction_id,
                call.tool_name,
                exc_info=True,
            )
            return None
        if owned is None:
            logger.warning(
                "[agent-tools] %s handed back table %s, which is no longer stored; reporting it as expired",
                call.tool_name,
                handed.extraction_id,
            )
            return ToolResultEvent(
                tool_call_id=call.tool_call_id,
                name=call.tool_name,
                content=t("agent.agent_tools.result.table_expired"),
                is_error=True,
            )
        if not owned:
            logger.warning(
                "[agent-tools] %s handed back table %s, which was not stored for user %s; using its answer text",
                call.tool_name,
                handed.extraction_id,
                user.id,
            )
            return None
        extracted = handed.to_extracted(call.tool_call_id)
        table_tools = await AggregatableTables.keep(extracted, agent, agent_config, run_context, thread, t.locale)
        await displayer.display_event(extracted, content=extracted.summary)
        return ToolResultEvent(
            tool_call_id=call.tool_call_id,
            name=call.tool_name,
            content=await LostTables.noted(RecordsToolResult.content(extracted, table_tools), run_context),
        )
