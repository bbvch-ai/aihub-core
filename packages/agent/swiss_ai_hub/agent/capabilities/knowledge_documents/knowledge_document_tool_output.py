import re
from typing import Annotated

from swiss_ai_hub.core.generative_ai import (
    DocumentMetadataVerdict,
    KnowledgeContentMatch,
    KnowledgeContentSearchResult,
    KnowledgeContentSearchTimeoutError,
    KnowledgeDocument,
    KnowledgeDocumentSummary,
    KnowledgeSemanticMatch,
    KnowledgeSemanticRanking,
    PathDateCounts,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.narrowed_listing import NarrowedListing
from swiss_ai_hub.agent.capabilities.knowledge_documents.recorded_types import RecordedTypes

_PASSAGES_SHOWN = 2
_PASSAGE_CHARS = 200
_NOISE = re.compile(r"(?:\s|\||-{3,}|█)+")
# Repeated in the result because models given a row condition kept reading documents to check it although the system
# prompt said not to; the latest tool result is what they act on.
_RANKING_NEXT = (
    "Next: keep the documents that are the kind of document the user asks about and leave out the others; do not read "
    "them to check a condition on their rows (an amount, a cap, a date), since the extraction checks it in every "
    "selected document."
)
# A model shown 2 of a workbook's 72 matching lines read one part of it and answered with the sum of that part as the
# total; the count alone did not stop it, so the result says what the shown lines cannot be used for.
_MORE_LINES_NEXT = (
    "Not every matching line is shown: never count or add up rows from the lines shown or from one part read with "
    "read_knowledge_document; a count or a total needs every matching row of the document."
)


class KnowledgeDocumentToolOutput:
    """How the document tools word their results for the model: compact lines, with the position and what to do next
    first, so a result cut to the loop's room never loses where to continue.

    In English whatever the run's locale, like the tool descriptions: the model reads these, never the user.
    """

    @staticmethod
    def listing(
        scope: KnowledgeDocumentRunScope,
        narrowed: NarrowedListing,
        offset: int,
        page_size: int,
        searched_glob: Annotated[str | None, "The glob searched when it is wider than the one asked for"] = None,
        types: Annotated[str | None, "The recorded types in scope; None when no document has one"] = None,
    ) -> str:
        """The types in scope stand on the first page only, and a type column only where some document has a type."""
        documents = narrowed.documents[offset : offset + page_size]
        total, path_dates = len(narrowed.documents), narrowed.path_dates
        end = offset + len(documents)
        position = f"Documents {offset + 1}-{end} of {total}" if documents else f"No documents at offset {offset}"
        more = f"; more with offset={end}" if end < total else ""
        period = (
            f" The period left out {path_dates.excluded} documents dated outside it by their path; of the documents "
            f"listed, {path_dates.undated} have no date in their path and are kept."
            if path_dates is not None
            else ""
        )
        searched = KnowledgeDocumentToolOutput._searched(searched_glob)
        filtered = KnowledgeDocumentToolOutput._filtered(narrowed, types is not None)
        header = f"{position}{more}. {scope.describe()}{period}{filtered}{searched}"
        columns = ["id | collection | path | pages"]
        columns += ["type"] if types is not None else []
        columns += ["match"] if narrowed.metadata_filter is not None else []
        lines = [
            KnowledgeDocumentToolOutput._listed(scope, document, narrowed, types is not None) for document in documents
        ]
        return "\n".join([header, *([types] if types and offset == 0 else []), " | ".join(columns), *lines])

    @staticmethod
    def types_in_scope(documents: list[KnowledgeDocumentSummary]) -> str | None:
        """The types a model can filter by, with their counts and attributes."""
        recorded = RecordedTypes.of(documents)
        if not recorded.counts:
            return None
        named = [f"{kind.value} ({count}: {RecordedTypes.attributes(kind)})" for kind, count in recorded.counts.items()]
        rest = f"; other or no type recorded ({recorded.unrecorded})" if recorded.unrecorded else ""
        return f"Recorded types in scope, with the attributes each carries: {'; '.join(named)}{rest}."

    @staticmethod
    def _filtered(narrowed: NarrowedListing, typed: Annotated[bool, "Whether any document in scope has a type"]) -> str:
        """Where nothing is classified, reading every document to tell is no way to answer, so the model is sent back to
        the tools that work without a recorded type."""
        counts = narrowed.metadata
        if counts is None:
            return ""
        if not typed:
            return (
                " No document in scope has a recorded type to filter by, so the type and attribute filter tells "
                "nothing here and left out none: find the documents with search_knowledge_content or "
                "rank_knowledge_documents instead of reading these one by one."
            )
        unsure = (
            f"; {counts.unknown} marked unknown and listed last, their type or value not recorded or only close to the "
            "one asked for: read them to tell or, when they are many, find the likely ones with "
            "search_knowledge_content or rank_knowledge_documents, and name the rest apart as unconfirmed"
            if counts.unknown
            else ""
        )
        return f" The type and attribute filter matched {counts.matched} and left out {counts.excluded}{unsure}."

    @staticmethod
    def _listed(
        scope: KnowledgeDocumentRunScope, document: KnowledgeDocumentSummary, narrowed: NarrowedListing, typed: bool
    ) -> str:
        cells = [KnowledgeDocumentToolOutput._entry(scope, document)]
        if typed:
            cells.append(", ".join(document.document_types) or document.document_type or "-")
        if narrowed.metadata_filter is not None:
            verdict = narrowed.metadata_filter.verdict(document, narrowed.period)
            cells.append("yes" if verdict is DocumentMetadataVerdict.MATCH else "unknown")
        return " | ".join(cells)

    @staticmethod
    def nothing_listed(
        scope: KnowledgeDocumentRunScope,
        examples: list[KnowledgeDocumentSummary],
        narrowed: NarrowedListing,
        searched_glob: Annotated[str | None, "The glob searched when it is wider than the one asked for"] = None,
        types: Annotated[str | None, "The recorded types in scope; None when no document has one"] = None,
    ) -> str:
        searched = KnowledgeDocumentToolOutput._searched(searched_glob)
        path_dates, metadata = narrowed.path_dates, narrowed.metadata
        if metadata is not None and metadata.excluded > 0:
            left_out = ", ".join(f"'{path}'" for path in metadata.excluded_examples)
            outside_period = (
                f" The period had already left out {path_dates.excluded} documents dated outside it by their path."
                if path_dates is not None and path_dates.excluded
                else ""
            )
            return (
                f"No document matches the type and attribute filter: the recorded types and values rule out all "
                f"{metadata.excluded} documents at this path{' and period' if path_dates is not None else ''}. "
                f"{scope.describe()} Left out, for example: {left_out}.{outside_period}{searched} "
                f"Say that none is recorded, or check with search_knowledge_content, since a recorded type can be "
                f"wrong.{f'\n{types}' if types else ''}"
            )
        if path_dates is not None and path_dates.excluded > 0:
            left_out = ", ".join(f"'{path}'" for path in path_dates.excluded_examples)
            return (
                f"No document path matches within the period: {path_dates.excluded} matching documents are dated "
                f"outside it by their path. {scope.describe()} Left out, for example: {left_out}.{searched}"
            )
        shapes = ", ".join(f"'{document.path}'" for document in examples) or "none, the collections are empty"
        return (
            f"No document path matches. {scope.describe()} Paths look like: {shapes}. "
            f"Try a broader glob such as '**/*name*', other file extensions, or a regex.{searched}"
        )

    @staticmethod
    def _searched(searched_glob: str | None) -> str:
        if searched_glob is None:
            return ""
        return f" Searched '{searched_glob}', since the date folder only repeats the period."

    @staticmethod
    def period_left_out(path_dates: PathDateCounts) -> str:
        """What a selection's period left out, with the paths `PathDateCounts` kept as examples, and how many documents
        without a date in their path it kept."""
        named = ", ".join(f"'{path}'" for path in path_dates.excluded_examples)
        unnamed = path_dates.excluded - len(path_dates.excluded_examples)
        more = f" and {unnamed} more" if unnamed else ""
        paths = f": {named}{more}" if named else ""
        kept = (
            f" {path_dates.undated} of the selected documents have no date in their path and are kept."
            if path_dates.undated
            else ""
        )
        return f"The period left out {path_dates.excluded} documents dated outside it by their path{paths}.{kept}"

    @staticmethod
    def unknown_collection(scope: KnowledgeDocumentRunScope, collection: str) -> str:
        """Named rather than answered with an empty result, which a model takes for a collection without documents."""
        return (
            f"No collection '{collection}' in scope. Name one exactly as 'database/collection' below, or leave "
            f"collection empty for all. {scope.describe()}"
        )

    @staticmethod
    def search(scope: KnowledgeDocumentRunScope, result: KnowledgeContentSearchResult, offset: int) -> str:
        if not result.matches:
            return (
                f"No document contains this. {scope.describe()} "
                "Try fewer or other words, another spelling, or is_regex with alternatives such as 'Acme|ACME AG'. "
                "File names are not searched: look for a document by its name with list_knowledge_documents, "
                "such as path_glob '**/*name*', before you say it is not there."
            )
        end = offset + len(result.matches)
        more = f"; more with offset={result.next_offset}" if result.next_offset is not None else ""
        header = f"Documents {offset + 1}-{end} of {result.total_documents} that contain it{more}. {scope.describe()}"
        lines = [header, *(KnowledgeDocumentToolOutput._match(scope, match) for match in result.matches)]
        if any(match.lines_truncated for match in result.matches):
            lines.append(_MORE_LINES_NEXT)
        return "\n".join(lines)

    @staticmethod
    def ranking(
        scope: KnowledgeDocumentRunScope, ranking: KnowledgeSemanticRanking, offset: int, page_size: int
    ) -> str:
        """One page of a ranking; its coverage comes before the page, so a model never takes it for the whole scope."""
        page = ranking.matches[offset : offset + page_size]
        coverage = KnowledgeDocumentToolOutput._coverage(ranking)
        if not page:
            return (
                f"No ranked documents at offset {offset}: the ranking holds {len(ranking.matches)}. {coverage} "
                f"{scope.describe()}"
            )
        end = offset + len(page)
        more = f"; more with offset={end}" if end < len(ranking.matches) else "; the ranking ends here"
        header = (
            f"Documents {offset + 1}-{end} of {len(ranking.matches)} ranked, most similar first{more}. {coverage} "
            f"{scope.describe()}"
        )
        lines = [header, "id | collection | path | pages | similarity"]
        lines.extend(KnowledgeDocumentToolOutput._ranked(scope, match) for match in page)
        lines.append(_RANKING_NEXT)
        return "\n".join(lines)

    @staticmethod
    def ranking_unavailable(problem: Exception) -> str:
        cause = (
            f"Ranking by meaning did not finish within {problem.timeout_seconds:g} s."
            if isinstance(problem, KnowledgeContentSearchTimeoutError)
            else f"Ranking by meaning is unavailable right now ({problem})."
        )
        return f"{cause} Find the documents with list_knowledge_documents and search_knowledge_content instead."

    @staticmethod
    def _coverage(ranking: KnowledgeSemanticRanking) -> str:
        """What the ranking leaves out: documents past its cut, and documents with no passage to be ranked by."""
        ranked, in_scope = len(ranking.matches), ranking.documents_in_scope
        if not in_scope:
            return "No documents are in scope."
        if ranking.capped:
            reach = f"Ranked the {ranked} closest of the {in_scope} documents in scope; narrow with path_glob."
        else:
            reach = f"Ranked {ranked} of the {in_scope} documents in scope."
        if not ranking.unranked:
            return reach
        return (
            f"{reach} {ranking.unranked} have no indexed passages and are not ranked at all; "
            "list_knowledge_documents and search_knowledge_content still find them."
        )

    @staticmethod
    def _ranked(scope: KnowledgeDocumentRunScope, match: KnowledgeSemanticMatch) -> str:
        passages = "\n".join(
            f"  > {KnowledgeDocumentToolOutput._compact(passage.text)}" for passage in match.passages[:_PASSAGES_SHOWN]
        )
        return f"{KnowledgeDocumentToolOutput._entry(scope, match.summary)} | {match.score:.2f}\n{passages}"

    @staticmethod
    def _compact(text: str) -> str:
        """A passage on one line: table rules and runs of whitespace say nothing about what a document is."""
        flat = _NOISE.sub(" ", text).strip()
        return flat if len(flat) <= _PASSAGE_CHARS else f"{flat[:_PASSAGE_CHARS]}…"

    @staticmethod
    def excerpt(scope: KnowledgeDocumentRunScope, document: KnowledgeDocument, citation_id: str | None = None) -> str:
        """`citation_id` is named apart from the id the tools take: a model told to cite documents by their id cited
        this hex id, which no chat client links."""
        summary = document.summary
        rest = (
            f" More with start={document.end}."
            if document.end < document.text_length
            else " This is the end of the document."
        )
        cite = f" Cite it as [{citation_id}], never by its id." if citation_id else ""
        header = (
            f"{summary.path} in {scope.identifier_of(summary.collection)} (id {summary.id}): "
            f"characters {document.start}-{document.end} of {document.text_length}.{rest}{cite}"
        )
        return f"{header}\n\n{document.text}"

    @staticmethod
    def _entry(scope: KnowledgeDocumentRunScope, document: KnowledgeDocumentSummary) -> str:
        pages = document.number_of_pages if document.number_of_pages is not None else "-"
        return f"{document.id} | {scope.identifier_of(document.collection)} | {document.path} | {pages}"

    @staticmethod
    def _match(scope: KnowledgeDocumentRunScope, match: KnowledgeContentMatch) -> str:
        lines = "\n".join(f"  line {line.line_number} at {line.start}: {line.text}" for line in match.lines)
        count = (
            f" ({match.matching_line_count} matching lines, the first {len(match.lines)} shown)"
            if match.lines_truncated
            else ""
        )
        return f"{KnowledgeDocumentToolOutput._entry(scope, match.summary)}{count}\n{lines}"
