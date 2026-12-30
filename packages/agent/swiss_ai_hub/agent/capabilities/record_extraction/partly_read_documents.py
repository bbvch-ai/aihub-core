import asyncio

from swiss_ai_hub.core.events.agent import NoticeKind, NoticeSeverity

from swiss_ai_hub.agent.capabilities.record_extraction.extracted_table_entry import ExtractedTableEntry
from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import Row, TableAggregation
from swiss_ai_hub.agent.capabilities.record_extraction.table_condition import TableCondition
from swiss_ai_hub.agent.capabilities.tool_loop.tool_approvals import ToolApprovals
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.context.run.run_context import RunContext
from swiss_ai_hub.agent.context.run.run_notice import RunNotice
from swiss_ai_hub.agent.i18n.agent_locale_handler import AgentLocaleHandler

DOCUMENTS_NAMED = 10
_ALREADY_SHOWN = (
    " The user is already shown which documents, so do not list them again; but do not present the figures as complete "
    "either."
)


class PartlyReadDocuments:
    """The documents behind a table's rows that were read only in part. The user learns of them from a notice, since
    a model told of them only in the tool's result left them out of one answer in five."""

    @staticmethod
    async def noted(
        context: ToolContext,
        run_context: RunContext,
        entry: ExtractedTableEntry,
        columns: list[str],
        rows: list[Row],
        counted: list[Row],
    ) -> list[str]:
        """What the model is told when `counted` holds rows of such documents, with the notice shown. The notice names
        every such document of the table, not only those counted: a missing row could have met any condition, and calls
        with other conditions then repeat one notice, which shows once, instead of adding a card each."""
        partly = await asyncio.to_thread(PartlyReadDocuments._rows, entry, columns, counted)
        if not partly:
            return []
        concerned = await asyncio.to_thread(PartlyReadDocuments._rows, entry, columns, rows)
        await RunNotice.show_once(
            run_context,
            context.displayer,
            NoticeKind.PARTLY_READ_DOCUMENTS,
            context.t("agent.base_agent.notice.partly_read_documents"),
            PartlyReadDocuments._named(context, entry, columns, concerned),
            severity=NoticeSeverity.WARNING,
        )
        told = f"{len(partly)} of the counted rows come from documents read only in part: rows may be missing."
        # The notices of a run another agent called stay on that run's own thread, which no one sees.
        return [told if await ToolApprovals.nobody_to_ask(run_context) else f"{told}{_ALREADY_SHOWN}"]

    @staticmethod
    def _rows(entry: ExtractedTableEntry, columns: list[str], rows: list[Row]) -> list[Row]:
        """Found by the mark on the file name, in the language the table was written in, which a turn in another
        language would not find."""
        t = AgentLocaleHandler(entry.locale)
        filename = t("agent.record_extraction.table.filename")
        if filename not in columns:
            return []
        mark = TableCondition(
            column=filename, operator="contains", value=t("agent.record_extraction.table.partly_read")
        )
        return TableAggregation.matching(columns, rows, [mark])

    @staticmethod
    def _named(context: ToolContext, entry: ExtractedTableEntry, columns: list[str], rows: list[Row]) -> list[str]:
        path = columns.index(AgentLocaleHandler(entry.locale)("agent.record_extraction.table.path"))
        documents = list(dict.fromkeys(row[path] for row in rows))
        more = len(documents) - DOCUMENTS_NAMED
        rest = [context.t("agent.record_extraction.summary.listed_more", count=more)] if more > 0 else []
        return [*documents[:DOCUMENTS_NAMED], *rest]
