from typing import Annotated

from pydantic import TypeAdapter
from swiss_ai_hub.core.topics import AgentInstanceTopic

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.thread.thread_context import ThreadContext

TABLES_KEY = "record_extraction_tables"
# The tables a conversation can still compute over, newest first; older ones stay downloadable from the chat.
TABLES_KEPT = 5
_ENTRIES = TypeAdapter(list[ExtractedTableEntry])


class ExtractedTables:
    """The tables extracted in a thread, per profile. The aggregation tool reads only these, so a model can never
    name a table of another conversation into its answer."""

    @staticmethod
    async def add(thread: ThreadContext, agent_id: str, entry: ExtractedTableEntry) -> None:
        """Kept in one step: several extractions of one turn finish side by side, and a table one of them read and wrote
        over would be lost, so a later question would compute over another table as the newest."""

        def with_entry(stored: list[dict]) -> list[dict]:
            kept = [known for known in _ENTRIES.validate_python(stored) if known.extraction_id != entry.extraction_id]
            return _ENTRIES.dump_python([entry, *kept][:TABLES_KEPT], mode="json")

        await thread.update(ExtractedTables._key(agent_id), with_entry, [])

    @staticmethod
    async def load(thread: ThreadContext, agent_id: str) -> list[ExtractedTableEntry]:
        return _ENTRIES.validate_python(await thread.get(ExtractedTables._key(agent_id), []))

    @staticmethod
    async def of_run(
        run_context: RunContext | None, topic: AgentInstanceTopic | None, agent_id: str
    ) -> list[ExtractedTableEntry]:
        """The run's conversation's tables, none for a run outside a conversation."""
        if run_context is None or topic is None:
            return []
        return await ExtractedTables.load(ThreadContext.for_topic(run_context.redis, topic), agent_id)

    @staticmethod
    def find(
        entries: list[ExtractedTableEntry], name: Annotated[str | None, "An extraction id or a file name"]
    ) -> ExtractedTableEntry:
        """The named table, or the newest when none is named."""
        if not entries:
            raise LookupError("No table was extracted in this conversation yet.")
        if not name:
            return entries[0]
        for entry in entries:
            if name.strip() in (entry.extraction_id, entry.file.filename):
                return entry
        known = ", ".join(f"{entry.extraction_id} ({entry.file.filename})" for entry in entries)
        raise LookupError(f"No table '{name}' in this conversation. Its tables, newest first: {known}.")

    @staticmethod
    def _key(agent_id: str) -> str:
        """Per profile: several agents may share a thread, and each computes over its own tables."""
        return f"{TABLES_KEY}:{agent_id}"
