from swiss_ai_hub.core.agents import AgentConfig
from swiss_ai_hub.core.events.agent import RecordsExtractedEvent

from swiss_ai_hub.agent.agents.agent import Agent
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_tools import ExtractedTableTools
from swiss_ai_hub.agent.capabilities.record_extraction.extracted_tables import ExtractedTables
from swiss_ai_hub.agent.capabilities.sandbox.sandbox_tools import RUN_COMMAND_TOOL
from swiss_ai_hub.agent.capabilities.tool_loop.tool_availability import ToolAvailability
from swiss_ai_hub.agent.capabilities.tool_loop.tool_loop_fields import ToolLoopFields
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext


class AggregatableTables:
    """Keeps a table for the table tools and the code sandbox, wherever it came from: the run's own extraction, or one
    an agent it asked as a tool handed back. Only where this run's model may call one of them, so a result never points
    it at a tool the profile disabled or the user switched off."""

    @staticmethod
    async def keep(
        extracted: RecordsExtractedEvent,
        agent: Agent,
        agent_config: AgentConfig,
        run_context: RunContext,
        thread: ThreadContext,
        locale: str,
    ) -> list[str]:
        """The tools the model may now call on the table, which are the ones it is told of; none when the table is not
        kept. A kept table is placed in the code sandbox whenever a later call uses it, even on a turn that switched
        Code Interpreter on only then."""
        if extracted.file is None:
            return []
        tools = await AggregatableTables._allowed(agent, agent_config, run_context)
        if not tools:
            return []
        entry = ExtractedTableEntry(
            extraction_id=extracted.extraction_id,
            file=extracted.file,
            sample=extracted.sample,
            partly_read=extracted.partly_read,
            locale=locale,
        )
        await ExtractedTables.add(thread, agent_config.agent_id, entry)
        return tools

    @staticmethod
    async def _allowed(agent: Agent, agent_config: AgentConfig, run_context: RunContext) -> list[str]:
        if not isinstance(agent_config, ToolLoopFields):
            return []
        table_tools = ExtractedTableTools.spec_functions if ExtractedTableTools.offered_for(agent_config) else []
        return [
            name
            for name in [*table_tools, RUN_COMMAND_TOOL]
            if await ToolAvailability.allows(
                name, type(agent).tool_set_offering(name), agent_config.tool_loop, run_context, type(agent)
            )
        ]
