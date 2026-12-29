from typing import Annotated

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.context.run.run_context import RunContext

LOST_TABLES_KEY = "record_extraction_lost_tables"
DELETED_COPIES_KEY = "record_extraction_deleted_table_copies"
READABLE_WITH_KEY = "record_extraction_deleted_table_copies_readable_with"


class LostTables:
    """The earlier tables this answer wanted to work on and found gone, from storage or from the code sandbox.

    The model extracts such a table again on its own and answers from the new one, whose rows can differ. Told of the
    loss only by the failing call, it never mentioned it: the results it writes the answer from came later and said
    nothing. So every later result of the run repeats it. A table whose copy in the sandbox alone was deleted is named
    apart: its rows can still be read, so it is neither lost nor to be extracted again."""

    @staticmethod
    async def add(
        run_context: RunContext | None,
        entry: ExtractedTableEntry,
        readable_with: Annotated[
            list[str] | None, "The tools that still read its rows, when only the sandbox's copy is gone"
        ] = None,
    ) -> None:
        if run_context is None:
            return
        named = f"{entry.file.filename} ({entry.file.row_count} rows)"

        def with_table(lost: dict[str, str]) -> dict[str, str]:
            return {**lost, entry.extraction_id: named}

        if readable_with:
            await run_context.set(READABLE_WITH_KEY, readable_with)
        await run_context.update(DELETED_COPIES_KEY if readable_with else LOST_TABLES_KEY, with_table, {})

    @staticmethod
    async def note(run_context: RunContext | None) -> Annotated[str, "Empty when no table was found gone"]:
        if run_context is None:
            return ""
        lost: dict[str, str] = await run_context.get(LOST_TABLES_KEY, {})
        copies: dict[str, str] = await run_context.get(DELETED_COPIES_KEY, {})
        notes = []
        if lost:
            notes.append(
                "**Tell the user in your answer, in their language: the file of the earlier table "
                f"{', '.join(lost.values())} is gone.** If its rows were extracted again, say that too, that the "
                "figures come from the new table, and how many rows each of the two has when the numbers differ."
            )
        if copies:
            tools: list[str] = await run_context.get(READABLE_WITH_KEY, [])
            notes.append(
                f"**The code sandbox's copy of the earlier table {', '.join(copies.values())} was deleted, but its "
                f"rows are still stored:** work on them with {' or '.join(tools)} instead of extracting them again. "
                "If they were extracted again, tell the user so in your answer, and that the figures come from the "
                "new table."
            )
        return "\n\n".join(notes)

    @staticmethod
    async def noted(content: str, run_context: RunContext | None) -> str:
        """The result below the note: the tool loop cuts a long result at its end."""
        note = await LostTables.note(run_context)
        return f"{note}\n\n{content}" if note else content
