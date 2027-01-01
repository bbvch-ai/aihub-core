import asyncio
import json
from datetime import date

from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.events.agent import RecordsExtractedEvent
from swiss_ai_hub.core.generative_ai import (
    DocumentMetadataCounts,
    ExtractedTableMarkup,
    ExtractionFileStore,
    PathDateCounts,
    RecordSchema,
    RecordValue,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.record_extraction.discounted_amounts import DiscountedAmounts
from swiss_ai_hub.agent.capabilities.record_extraction.document_condition_text import DocumentConditionText
from swiss_ai_hub.agent.capabilities.record_extraction.document_extracted_event import DocumentExtractedEvent
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_column_sums import ExtractionColumnSums
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_row_order import ExtractionRowOrder
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_run import ExtractionRun
from swiss_ai_hub.agent.capabilities.record_extraction.table_aggregation import TableAggregation

# Every row is in the CSV file; the event carries a preview. Open WebUI re-renders a whole message on every event, so
# the preview stays within what the pipe shows inline (100 rows, 64,000 characters), and its JSON-escaped size (every
# non-ASCII character six bytes) stays far below the broker's 1 MB limit, also where an answer carries it twice.
PREVIEW_ROWS = 100
PREVIEW_CHARACTERS = 60_000
PREVIEW_BYTES = 150_000
# A preview cell holds at most this much of a long value, such as a whole clause or an invoice's list of items, marked
# so the reader sees the cut; the file keeps it whole. Chat clients squeeze a wide table into the answer's width, so a
# longer cell wraps into a column many lines deep and stretches its whole row.
CELL_CHARACTERS = 100
CELL_CUT_MARK = "…"
# The summary's worst case without notices (counts, preview, criteria, condition with its period, the period's counts
# and left-out paths, the skipped and failed blocks full, three file lists full) stays about 5 kB below its cap, so only
# notices are ever cut.
SUMMARY_BYTES = 30_000
FAILED_FILES_LISTED = 30
FAILED_LIST_BYTES = 8_000
SKIPPED_LIST_BYTES = 5_000
MISREAD_LIST_BYTES = 2_000
LISTED_BYTES = 3_000
# Equal to `PathDateCounts.EXCLUDED_EXAMPLE_BYTES`, which already bounds the examples when they are collected.
PATH_DATE_LIST_BYTES = 2_000
CRITERIA_CHARACTERS = 1_000
CONDITION_CHARACTERS = 500
# Row files are read side by side, a bounded number at once, so a thousand documents neither run one by one nor open
# a thousand connections.
ROW_FILES_AT_ONCE = 16
SUMMARY_KEY = "agent.record_extraction.summary"
PATH_KEY = "agent.record_extraction.table.path"


class ExtractionTable:
    """One table across every document of an extraction, each row naming the file it came from: stored whole as a CSV
    file, previewed on the event, with the summary that says what the table holds and what it does not."""

    @staticmethod
    async def assemble(
        run: ExtractionRun,
        results: list[DocumentExtractedEvent],
        t: LocaleHandler,
        owner: UserIdentity | None = None,
    ) -> RecordsExtractedEvent:
        ordered = sorted(
            {result.request_event_id: result for result in results}.values(),
            key=lambda result: (
                result.document.collection.bucket_name,
                result.document.collection.namespace_name,
                result.document.path,
            ),
        )
        unsure = sum(result.unsure_count for result in ordered)
        columns = ExtractionTable._columns(run, t, with_match=bool(unsure))
        rows = await ExtractionTable._rows(ordered)
        found = [
            ExtractionTable._values(run, result, row, t, with_match=bool(unsure))
            for result, document_rows in zip(ordered, rows, strict=True)
            for row in document_rows
        ]
        misread = ExtractionTable._without_contradictions(run, columns, found, t)
        unread = ExtractionTable._without_amount(run, columns, found, t)
        amounts = DiscountedAmounts.among(columns)
        incomplete = columns[amounts.before] if amounts is not None and misread else None
        empty = ExtractionTable._empty_columns(found)
        found = ExtractionTable._sorted(run, found, empty, t)
        table, shown = ExtractionTable.preview(*ExtractionTable._without(columns, found, empty))
        failed = [result for result in ordered if result.failure_reason is not None]
        skipped = [result for result in ordered if result.skipped_reason is not None]
        stored = (
            await ExtractionFileStore.put_table(
                run.extraction_id, ExtractionTable.filename(run), columns, found, owner=owner
            )
            if found
            else None
        )
        # For the model only: a sample's sums cover five documents, and none answers for the selection.
        sums, units = ([], []) if run.sample else ExtractionColumnSums.of(columns, found)
        sums = [(column, total) for column, total in sums if column != incomplete]
        return RecordsExtractedEvent(
            extraction_id=run.extraction_id,
            columns=columns,
            table=table,
            file=stored,
            summary=ExtractionTable._summary(
                run,
                ordered,
                failed,
                len(found),
                shown,
                unsure,
                [columns[index] for index in sorted(empty) if columns[index] != incomplete],
                misread,
                unread,
                t,
            ),
            sums=ExtractionTable._sums_line(sums, units, len(found), unsure, t),
            unit_columns=units,
            file_count=len(ordered),
            failed_count=len(failed),
            skipped_count=len(skipped),
            row_count=shown,
            total_row_count=len(found),
            truncated=run.cut_short,
            awaiting_confirmation=run.sample and not run.above_ceiling,
            sample=run.sample,
            matches_may_be_missing=run.metadata is not None and run.metadata.matches_may_be_missing,
            tool_call_id=run.tool_call_id,
        )

    @staticmethod
    async def _rows(results: list[DocumentExtractedEvent]) -> list[list[dict[str, RecordValue]]]:
        limit = asyncio.Semaphore(ROW_FILES_AT_ONCE)

        async def load(result: DocumentExtractedEvent) -> list[dict[str, RecordValue]]:
            if result.rows_key is None:
                return []
            async with limit:
                return await ExtractionFileStore.rows(result.rows_key)

        return list(await asyncio.gather(*(load(result) for result in results)))

    @staticmethod
    def _without_contradictions(
        run: ExtractionRun, columns: list[str], rows: list[list[RecordValue]], t: LocaleHandler
    ) -> list[str]:
        """Empties each amount before discount that its own discount contradicts, and names it with the figures read:
        the model may have misread it, but the document may also be wrong, which only a look at it can tell."""
        amounts = DiscountedAmounts.among(columns)
        if amounts is None:
            return []
        path = ExtractionTable._source_columns(run, t).index(t(PATH_KEY))
        named: list[str] = []
        for row in rows:
            contradiction = amounts.contradiction(row)
            if contradiction is not None:
                named.append(f"{row[path]} ({contradiction})")
                row[amounts.before] = None
        return named

    @staticmethod
    def _without_amount(
        run: ExtractionRun, columns: list[str], rows: list[list[RecordValue]], t: LocaleHandler
    ) -> list[str]:
        """The file of each row without an amount after discount: a page read without its largest amount left an
        invoice with a tenth of its total, and its discount was then reported as wrong for a turnover that small. None
        when no row has one, since the summary names such a column itself."""
        amounts = DiscountedAmounts.among(columns)
        if amounts is None:
            return []
        path = ExtractionTable._source_columns(run, t).index(t(PATH_KEY))
        unread = [str(row[path]) for row in rows if row[amounts.after] in (None, "")]
        return unread if len(unread) < len(rows) else []

    @staticmethod
    def _empty_columns(rows: list[list[RecordValue]]) -> set[int]:
        """The positions of the columns no row has a value in: shown, each takes room from the columns that have one.
        Positions, not labels, because a field can carry a source column's label ("File")."""
        if not rows:
            return set()
        return {
            index
            for index in range(len(rows[0]))
            if all(row[index] is None or str(row[index]).strip() == "" for row in rows)
        }

    @staticmethod
    def _sorted(
        run: ExtractionRun, rows: list[list[RecordValue]], empty: set[int], t: LocaleHandler
    ) -> list[list[RecordValue]]:
        """The rows by their first data column with a value. The columns naming the source come first in the table but
        do not decide, as sorting by path spreads equal values over the table; rows that tie stay in source order."""
        first_field = len(ExtractionTable._source_columns(run, t))
        fields = range(first_field, first_field + len(run.field_names))
        first = next((index for index in fields if index not in empty), None)
        return rows if first is None else ExtractionRowOrder.by_column(rows, first)

    @staticmethod
    def _without(
        columns: list[str], rows: list[list[RecordValue]], left_out: set[int]
    ) -> tuple[list[str], list[list[RecordValue]]]:
        kept = [index for index in range(len(columns)) if index not in left_out]
        return [columns[index] for index in kept], [[row[index] for index in kept] for row in rows]

    @staticmethod
    def filename(run: ExtractionRun, today: date | None = None) -> str:
        """Named after what was asked for, so a download folder tells tables apart: the one document type the run was
        filtered by and the period it covers, or the day it ran without one. The storage key keeps the extraction id,
        so two runs with the same name never overwrite each other."""
        types = run.metadata_filter.types if run.metadata_filter is not None else []
        subject = types[0].value.replace("_", "-") if len(types) == 1 else "table"
        return f"{subject}_{ExtractionTable._period_part(run, today or date.today())}.csv"

    @staticmethod
    def _period_part(run: ExtractionRun, today: date) -> str:
        period = run.period
        if period is None:
            return today.isoformat()
        if period.start is None:
            return f"until_{period.end}"
        if period.end is None:
            return f"from_{period.start}"
        if period.start == period.end:
            return period.start.isoformat()
        return f"{period.start}_to_{period.end}"

    @staticmethod
    def preview(columns: list[str], rows: list[list[RecordValue]]) -> tuple[str, int]:
        """The first rows as a markdown table within the preview's limits, marked so later turns condense it, and how
        many that is. At least one row is shown whenever there is one: cells are capped, so a single row always fits."""
        if not rows:
            return "", 0
        header = [ExtractionTable._line(columns), ExtractionTable._line(["---"] * len(columns))]
        size = sum(ExtractionTable.serialized_bytes(line) for line in header)
        characters = sum(len(line) + 1 for line in header)
        lines: list[str] = []
        for row in rows[:PREVIEW_ROWS]:
            line = ExtractionTable._line([ExtractionTable._cell(value) for value in row])
            size += ExtractionTable.serialized_bytes(line)
            characters += len(line) + 1
            if lines and (size > PREVIEW_BYTES or characters > PREVIEW_CHARACTERS):
                break
            lines.append(line)
        return ExtractedTableMarkup.wrap("\n".join([*header, *lines]), len(lines)), len(lines)

    @staticmethod
    def _source_columns(run: ExtractionRun, t: LocaleHandler) -> list[str]:
        """The columns naming each row's document, before the fields; `_values` fills them in the same order."""
        source = [t(PATH_KEY), t("agent.record_extraction.table.filename")]
        if run.show_collection:
            source.insert(0, t("agent.record_extraction.table.collection"))
        return source

    @staticmethod
    def _columns(run: ExtractionRun, t: LocaleHandler, with_match: bool) -> list[str]:
        source = ExtractionTable._source_columns(run, t)
        match = [t("agent.record_extraction.table.match")] if with_match else []
        taken = {TableAggregation.folded(column) for column in [*source, *match]}
        fields = [ExtractionTable._apart(name.replace("_", " ").capitalize(), taken) for name in run.field_names]
        return [*source, *fields, *match]

    @staticmethod
    def _apart(header: str, taken: set[str]) -> str:
        """A field named like a column the table adds itself ("File", "Match") or like another field gets a number, so
        neither a figure nor a note over the table reads the wrong column."""
        unique, number = header, 2
        while TableAggregation.folded(unique) in taken:
            unique, number = f"{header} {number}", number + 1
        taken.add(TableAggregation.folded(unique))
        return unique

    @staticmethod
    def _values(
        run: ExtractionRun,
        result: DocumentExtractedEvent,
        row: dict[str, RecordValue],
        t: LocaleHandler,
        with_match: bool,
    ) -> list[RecordValue]:
        document = result.document
        filename = document.filename
        if result.partly_read:
            filename = f"{filename} {t('agent.record_extraction.table.partly_read')}"
        source: list[RecordValue] = [document.path, filename]
        if run.show_collection:
            source.insert(0, f"{document.collection.bucket_name}/{document.collection.namespace_name}")
        values = [*source, *(row.get(name) for name in run.field_names)]
        if with_match:
            unsure = row.get(RecordSchema.MATCH_FIELD) == RecordSchema.MATCH_UNSURE
            values.append(t(f"agent.record_extraction.table.match_{'unsure' if unsure else 'yes'}"))
        return values

    @staticmethod
    def _cell(value: RecordValue) -> str:
        if value is None:
            return ""
        text = str(value)
        if len(text) > CELL_CHARACTERS:
            text = text[: CELL_CHARACTERS - len(CELL_CUT_MARK)] + CELL_CUT_MARK
        return text.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()

    @staticmethod
    def serialized_bytes(line: str) -> int:
        """The bytes a line adds to an event's JSON as events are serialized (`BaseEvent.model_dump_json`: every
        non-ASCII character escaped to six bytes), without the quotes, plus its escaped line break."""
        return len(json.dumps(line)) - 2 + len("\\n")

    @staticmethod
    def _line(cells: list[str]) -> str:
        return f"| {' | '.join(cells)} |"

    @staticmethod
    def _summary(
        run: ExtractionRun,
        results: list[DocumentExtractedEvent],
        failed: list[DocumentExtractedEvent],
        found: int,
        shown: int,
        unsure: int,
        empty: list[str],
        misread: list[str],
        unread: list[str],
        t: LocaleHandler,
    ) -> str:
        """Counts first and notices last, the failed files before the notices: `capped` cuts from the end, and only
        notices can grow beyond what the budgets below hold."""
        key = SUMMARY_KEY
        if run.sample:
            counted = "sample_counts_ceiling" if run.above_ceiling else "sample_counts"
            counts = t(f"{key}.{counted}", files=len(results), total=run.total_documents, rows=found)
        else:
            counts = t(f"{key}.counts", files=len(results), rows=found, failed=len(failed))
        lines = [counts]
        if shown < found:
            lines.append(t(f"{key}.preview", shown=shown, rows=found))
        if empty:
            lines.append(t(f"{key}.empty_columns", columns=", ".join(empty)))
        if run.criteria:
            lines.append(t(f"{key}.criteria", criteria=run.criteria))
        lines.extend(ExtractionTable._document_lines(run, results, t))
        if unsure:
            lines.append(t(f"{key}.unsure", count=unsure))
        if misread:
            listed = ExtractionTable._listed(misread, t, limit_bytes=MISREAD_LIST_BYTES)
            lines.append(t(f"{key}.contradictory_discounts", count=len(misread), rows=listed))
        if unread:
            listed = ExtractionTable._listed(list(dict.fromkeys(unread)), t, limit_bytes=MISREAD_LIST_BYTES)
            lines.append(t(f"{key}.unread_amounts", count=len(unread), files=listed))
        partly_read = [result.document.path for result in results if result.partly_read]
        if partly_read:
            lines.append(t(f"{key}.partly_read", files=ExtractionTable._listed(partly_read, t)))
        if failed:
            entries = [(result.document.path, result.failure_reason or "") for result in failed]
            lines.append(
                ExtractionTable._with_reasons(
                    entries, t(f"{key}.failed_files"), f"{key}.failed_more", FAILED_LIST_BYTES, t
                )
            )
        lines.extend(run.notices)
        return ExtractionTable.capped("\n\n".join(lines))

    @staticmethod
    def _sums_line(sums: list[tuple[str, str]], units: list[str], rows: int, unsure: int, t: LocaleHandler) -> str:
        if not sums:
            return ""
        written = " · ".join(f"{column} {total}" for column, total in sums)
        line = (
            t(f"{SUMMARY_KEY}.sums_with_unsure", sums=written, rows=rows, unsure=unsure)
            if unsure
            else t(f"{SUMMARY_KEY}.sums", sums=written, rows=rows)
        )
        return f"{line} {t(f'{SUMMARY_KEY}.sums_per_unit', units=', '.join(units))}" if units else line

    @staticmethod
    def _document_lines(run: ExtractionRun, results: list[DocumentExtractedEvent], t: LocaleHandler) -> list[str]:
        """The document condition with its period, what the period and the condition left out or left open, then the
        documents that yielded no rows."""
        key = SUMMARY_KEY
        lines = ExtractionTable._condition_lines(run, t)
        skipped = [(result.document.path, result.skipped_reason) for result in results if result.skipped_reason]
        if skipped:
            header = t(f"{key}.skipped", count=len(skipped))
            lines.append(ExtractionTable._with_reasons(skipped, header, f"{key}.skipped_more", SKIPPED_LIST_BYTES, t))
        empty = [
            result.document.path
            for result in results
            if not result.row_count and result.failure_reason is None and result.skipped_reason is None
        ]
        if empty:
            lines.append(t(f"{key}.no_rows", files=ExtractionTable._listed(empty, t)))
        # An unsure document without rows has nothing to check; it is named under "No rows from" only.
        document_unsure = [result.document.path for result in results if result.document_unsure and result.row_count]
        if document_unsure:
            lines.append(t(f"{key}.documents_unsure", files=ExtractionTable._listed(document_unsure, t)))
        return lines

    @staticmethod
    def _condition_lines(run: ExtractionRun, t: LocaleHandler) -> list[str]:
        """The user's condition, cut before the period is appended so the period is never what the cut drops."""
        key = SUMMARY_KEY
        cut = ExtractionTable._cut(run.document_condition) if run.document_condition else None
        condition = DocumentConditionText.of(cut, run.period, t)
        lines = [t(f"{key}.document_condition", condition=condition)] if condition else []
        if run.path_dates is not None:
            lines.extend(ExtractionTable.path_date_lines(run.path_dates, t))
        if run.metadata is not None:
            lines.extend(ExtractionTable.metadata_lines(run.metadata, t))
        return lines

    @staticmethod
    def metadata_lines(counts: DocumentMetadataCounts, t: LocaleHandler) -> list[str]:
        """How the type and attribute filter sorted the documents, whether wanted ones may be among those a recorded
        name left out, and the first paths it left out; when it left out every one and was set aside, only that, since
        nothing was left out after all."""
        key = SUMMARY_KEY
        if counts.set_aside:
            return [t(f"{key}.metadata_set_aside", excluded=counts.excluded)]
        lines: list[str] = []
        if counts.total > 0:
            unrecorded = counts.unknown - counts.named_in_text
            lines.append(t(f"{key}.metadata", matched=counts.matched, excluded=counts.excluded, unknown=unrecorded))
        if counts.named_in_text:
            lines.append(t(f"{key}.metadata_named", count=counts.named_in_text))
        if counts.matches_may_be_missing:
            lines.append(ExtractionTable._missing_line(counts, t))
        if counts.excluded_examples:
            files = ExtractionTable._listed(
                counts.excluded_examples, t, limit_bytes=PATH_DATE_LIST_BYTES, total=counts.excluded
            )
            lines.append(t(f"{key}.metadata_excluded", files=files))
        return lines

    @staticmethod
    def _missing_line(counts: DocumentMetadataCounts, t: LocaleHandler) -> str:
        """Why wanted documents may be among those left out by a recorded name, and what the user can do about it."""
        if counts.names_unsearched:
            return t(f"{SUMMARY_KEY}.metadata_names_unsearched", count=counts.excluded_by_name)
        if counts.named_beyond_limit:
            return t(f"{SUMMARY_KEY}.metadata_named_beyond_limit", count=counts.named_beyond_limit)
        return t(f"{SUMMARY_KEY}.metadata_excluded_by_name", count=counts.excluded_by_name)

    @staticmethod
    def path_date_lines(counts: PathDateCounts, t: LocaleHandler) -> list[str]:
        """How the period sorted the documents by their paths, and the first paths it left out."""
        key = SUMMARY_KEY
        lines: list[str] = []
        if counts.total > 0:
            lines.append(
                t(f"{key}.path_dates", in_range=counts.in_range, excluded=counts.excluded, undated=counts.undated)
            )
        if counts.excluded_examples:
            files = ExtractionTable._listed(
                counts.excluded_examples, t, limit_bytes=PATH_DATE_LIST_BYTES, total=counts.excluded
            )
            lines.append(t(f"{key}.path_dates_excluded", files=files))
        return lines

    @staticmethod
    def _cut(condition: str) -> str:
        if len(condition) <= CONDITION_CHARACTERS:
            return condition
        return condition[: CONDITION_CHARACTERS - 1] + "…"

    @staticmethod
    def _listed(entries: list[str], t: LocaleHandler, limit_bytes: int = LISTED_BYTES, total: int | None = None) -> str:
        """The first entries, as many as fit, and how many more there are, so a long list never hides that it was
        shortened; `total` counts entries the caller did not pass."""
        listed: list[str] = []
        size = 0
        for entry in entries[:FAILED_FILES_LISTED]:
            size += ExtractionTable.serialized_bytes(entry)
            if size > limit_bytes and listed:
                break
            listed.append(entry)
        more = (total if total is not None else len(entries)) - len(listed)
        if more <= 0:
            return ", ".join(listed)
        return f"{', '.join(listed)}, {t(f'{SUMMARY_KEY}.listed_more', count=more)}"

    @staticmethod
    def _with_reasons(
        entries: list[tuple[str, str]],
        header: str,
        more_key: str,
        limit_bytes: int,
        t: LocaleHandler,
    ) -> str:
        """The files with their reasons under a header, as many as fit, and how many more there are."""
        listed: list[str] = []
        size = 0
        for path, reason in entries[:FAILED_FILES_LISTED]:
            entry = f"- {path}: {reason}"
            size += ExtractionTable.serialized_bytes(entry)
            if size > limit_bytes:
                break
            listed.append(entry)
        if len(listed) < len(entries):
            listed.append(t(more_key, count=len(entries) - len(listed)))
        return f"{header}\n\n" + "\n".join(listed)

    @staticmethod
    def capped(summary: str) -> str:
        """The summary within its share of the largest event; only notices from a model can make it this long, and as
        they come last, they are the part that gives way."""
        while ExtractionTable.serialized_bytes(summary) > SUMMARY_BYTES:
            summary = summary[: int(len(summary) * 0.9)].rstrip() + "…"
        return summary
