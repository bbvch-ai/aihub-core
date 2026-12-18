from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.events.agent import RecordsExtractedEvent

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import (
    AGGREGATE_EXTRACTED_TABLE_TOOL,
    ExtractedTableTools,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.tool_loop.tool_availability import ToolAvailability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext


class AggregatableTables:
    """Keeps a table for the aggregation tool, wherever it came from: the run's own extraction, or one an agent it
    asked as a tool handed back. Only where this run's model may call the tool, so a result never points it there
    when the profile disabled it."""

    @staticmethod
    async def keep(
        extracted: RecordsExtractedEvent,
        agent: Agent,
        agent_config: AgentConfig,
        run_context: RunContext,
        thread: ThreadContext,
        locale: str,
    ) -> bool:
        """Whether the table is now kept, which is when the model is told it may compute over it."""
        if extracted.file is None or not await AggregatableTables._allowed(agent, agent_config, run_context):
            return False
        entry = ExtractedTableEntry(
            extraction_id=extracted.extraction_id, file=extracted.file, sample=extracted.sample, locale=locale
        )
        await ExtractedTables.add(thread, agent_config.agent_id, entry)
        return True

    @staticmethod
    async def _allowed(agent: Agent, agent_config: AgentConfig, run_context: RunContext) -> bool:
        if not isinstance(agent_config, ToolLoopFields) or not ExtractedTableTools.offered_for(agent_config):
            return False
        tool_set = type(agent).tool_set_offering(AGGREGATE_EXTRACTED_TABLE_TOOL)
        return await ToolAvailability.allows(
            AGGREGATE_EXTRACTED_TABLE_TOOL, tool_set, agent_config.tool_loop, run_context, type(agent)
        )
