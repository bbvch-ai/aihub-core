import asyncio
from typing import Annotated, Any

from llama_index.core.tools.tool_spec.base import BaseToolSpec
from pydantic import TypeAdapter, ValidationError
from swiss_ai_hub.core.events.agent import KnowledgeDocumentReadEvent
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentAttributeCondition,
    DocumentMetadataFilter,
    DocumentType,
    KnowledgeContentSearch,
    KnowledgeContentSearchLimits,
    KnowledgeContentSearchTimeoutError,
    KnowledgeDocument,
    KnowledgeDocumentNotFoundError,
    KnowledgeDocumentPendingError,
    KnowledgeDocumentReader,
    KnowledgeSearchBudget,
    KnowledgeSemanticRanking,
    KnowledgeSemanticSearch,
    KnowledgeSemanticSearchUnavailableError,
    PathDateRange,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_fields import KnowledgeDocumentFields
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_scope import KnowledgeDocumentScope
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_tool_output import (
    KnowledgeDocumentToolOutput,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.narrowed_listing import NarrowedListing
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.tool_loop.tool_context import ToolContext
from swiss_ai_hub.agent.capabilities.tool_loop.tool_options import ToolOptions
from swiss_ai_hub.agent.i18n.agent_locale_string import AgentLocaleString

LIST_KNOWLEDGE_DOCUMENTS_TOOL = "list_knowledge_documents"
SEARCH_KNOWLEDGE_CONTENT_TOOL = "search_knowledge_content"
READ_KNOWLEDGE_DOCUMENT_TOOL = "read_knowledge_document"
RANK_KNOWLEDGE_DOCUMENTS_TOOL = "rank_knowledge_documents"

# Sized so a page stays well inside the loop's default result room (4,000 tokens): a cut page loses its last entries.
LISTING_PAGE_SIZE = 60
SEARCH_PAGE_LIMITS = KnowledgeContentSearchLimits(max_documents=20, max_lines_per_document=2, max_line_chars=160)
RANKING_PAGE_SIZE = 15
# A document ranks by its closest passage, so more passages would not change the order; two are shown per document,
# which with the page size keeps a page near 2,500 tokens, and fetching only those keeps a whole ranking's text small.
RANKING_PASSAGES = 2
RANKING_TIMEOUT_SECONDS = 20.0
READ_CHARACTERS = 12_000
_EXAMPLE_PATHS = 3
# Written out because a model shown only the nested schema guessed its keys (attribute_name, operator, value).
_CONDITION_EXAMPLES = (
    '[{"attribute": "document_parties", "contains": "Hooli"}] or '
    '[{"attribute": "document_total_amount", "at_least": "10000", "currency": "CHF"}]'
)


class KnowledgeDocumentTools(BaseToolSpec):
    """Whole knowledge documents for the model: list and match their paths, search their text, read them, and rank them
    by meaning.

    Vector search returns similar excerpts; these return every match and whole files, which questions about exact
    terms, all documents of a kind, or one document's full content need. The ranking is vector search grouped by
    document and confined to the same documents, for the documents a request describes in other words. Offered only
    when the profile switches them on, and only over the collections the asking user may read, cut to the profile's
    glob before the model sees any. Errors raise, so the loop marks them as failed calls and the model can retry with
    what the message says.
    """

    spec_functions = [
        LIST_KNOWLEDGE_DOCUMENTS_TOOL,
        SEARCH_KNOWLEDGE_CONTENT_TOOL,
        READ_KNOWLEDGE_DOCUMENT_TOOL,
        RANK_KNOWLEDGE_DOCUMENTS_TOOL,
    ]

    def __init__(self, context: ToolContext) -> None:
        self.context = context
        config = context.agent_config
        if not isinstance(config, KnowledgeDocumentFields) or not config.knowledge_documents.enabled:
            self.spec_functions = []

    @staticmethod
    def _options(tool: str) -> dict[str, Any]:
        return {
            "label": AgentLocaleString.from_i18n_path(f"agent.knowledge_documents.tools.{tool}.label"),
            "approval_summary": AgentLocaleString.from_i18n_path(f"agent.knowledge_documents.tools.{tool}.approval"),
        }

    @ToolOptions.of(**_options(LIST_KNOWLEDGE_DOCUMENTS_TOOL))
    async def list_knowledge_documents(
        self,
        path_glob: Annotated[
            str, "Glob on the path in its collection, e.g. 'invoices/**' or '**/*acme*'; '**' lists all."
        ],
        collection: Annotated[
            str | None, "Only this collection, as 'database/collection' the results list it; null for all of them."
        ] = None,
        path_regex: Annotated[str | None, "A regular expression the path must also contain, e.g. '(?i)acme'."] = None,
        period_start: Annotated[
            str | None,
            "First day of a period, YYYY-MM-DD: documents whose path dates them before it (a year folder, 2026-03, "
            "20260406) are left out; paths without a date stay.",
        ] = None,
        period_end: Annotated[
            str | None,
            "Last day of a period, YYYY-MM-DD: documents whose path dates them after it are left out; paths without a "
            "date stay.",
        ] = None,
        document_types: Annotated[
            list[DocumentType] | None,
            "Only documents recorded as one of these types, e.g. ['contract'] for 'our contracts'; null for all types.",
        ] = None,
        attribute_conditions: Annotated[
            list[DocumentAttributeCondition] | None,
            f"Conditions on values recorded for a document, all of which must hold, e.g. {_CONDITION_EXAMPLES}; "
            "null for none. A period goes into period_start and period_end instead.",
        ] = None,
        offset: Annotated[int, "Where the page starts, from a previous result's 'more with offset='."] = 0,
    ) -> str:
        """Lists the documents of our knowledge collections whose path matches, with ids for the other document
        tools. Use it to find documents by name, folder or file type, by the kind of document, party, amount or date
        recorded for them, or to see what a collection holds. For a kind of document pass document_types with
        path_glob '**', since file names rarely tell it. A path starts
        inside its collection, so name a collection in collection, never in path_glob. For a period, pass period_start
        and period_end rather than a year in the glob. Paths are matched ignoring case; a glob that is too narrow
        misses files, so prefer '**/*acme*' over '*.pdf'."""
        date_range = PathDateRange.written(period_start, period_end)
        metadata_filter = self._metadata_filter(document_types, attribute_conditions)
        scope = await KnowledgeDocumentScope.for_tool(self.context)
        everything = await KnowledgeDocumentReader.list_documents(self._named(scope, collection))
        allowed = scope.allowed(everything)
        glob = self._without_period_folders(path_glob, path_regex, date_range)
        searched_glob = glob if glob != path_glob else None
        matching = allowed.matching_glob(glob)
        if path_regex:
            matching = matching.matching_regex(path_regex)
        narrowed = await asyncio.to_thread(NarrowedListing.of, matching, date_range, metadata_filter)
        types = KnowledgeDocumentToolOutput.types_in_scope(allowed.documents)
        if not narrowed.documents:
            return KnowledgeDocumentToolOutput.nothing_listed(
                scope, allowed.documents[:_EXAMPLE_PATHS], narrowed, searched_glob, types
            )
        return KnowledgeDocumentToolOutput.listing(scope, narrowed, offset, LISTING_PAGE_SIZE, searched_glob, types)

    @staticmethod
    def _metadata_filter(document_types: object, attribute_conditions: object) -> DocumentMetadataFilter | None:
        """The filter as the model passed it, as raw values or empty lists. A condition code cannot compare fails the
        call: nothing judges a listing afterwards, so dropping it would list documents that do not meet it."""
        try:
            types = TypeAdapter(list[DocumentType]).validate_python(document_types or [])
        except ValidationError as error:
            known = ", ".join(kind.value for kind in DocumentType if kind is not DocumentType.OTHER)
            raise ValueError(f"document_types must be a list of these types: {known}. {error}") from error
        try:
            conditions = TypeAdapter(list[DocumentAttributeCondition]).validate_python(attribute_conditions or [])
        except ValidationError as error:
            raise ValueError(f"attribute_conditions must look like {_CONDITION_EXAMPLES}. {error}") from error
        unreadable = [condition.attribute.value for condition in conditions if condition.readable() is None]
        if unreadable:
            raise ValueError(
                f"The conditions on {', '.join(unreadable)} state nothing to compare: give a text attribute contains, "
                "a date at_least or at_most as YYYY-MM-DD, and an amount at_least or at_most as a number."
            )
        return DocumentMetadataFilter.of(types, conditions)

    def _without_period_folders(self, path_glob: str, path_regex: str | None, date_range: PathDateRange | None) -> str:
        """The glob without the date folders that only repeat the period, unless the user wrote them as a path: a model
        lists invoices/2025/** next to the period 2025, which leaves out every document without a date in its path. An
        empty regex is none, as models fill optional arguments with one."""
        if date_range is None:
            return path_glob
        location = RequestedLocation(collection=None, path_glob=path_glob, path_regex=path_regex or None)
        return location.without_period_folders(date_range, self.context.user_text).path_glob or path_glob

    @ToolOptions.of(**_options(SEARCH_KNOWLEDGE_CONTENT_TOOL))
    async def search_knowledge_content(
        self,
        query: Annotated[str, "Exact text to find, e.g. a supplier, an order number or 'RFC 9000'."],
        is_regex: Annotated[bool, "Whether the query is a regular expression, e.g. 'Acme( AG)?|ACME'."] = False,
        case_sensitive: Annotated[bool, "Whether letter case must match; ignored by default."] = False,
        path_glob: Annotated[str | None, "Only documents whose path in their collection matches this glob."] = None,
        collection: Annotated[
            str | None, "Only this collection, as 'database/collection' the results list it; null for all of them."
        ] = None,
        offset: Annotated[int, "Where the page starts, from a previous result's 'more with offset='."] = 0,
    ) -> str:
        """Finds every knowledge document whose text contains the query, with the matching lines and ids. Unlike
        the knowledge search, which returns similar excerpts, this finds exact terms in all documents, so use it for
        names, numbers and codes, or to find all documents that mention something. It does not search file names: to
        find a document by its name, use list_knowledge_documents."""
        scope = await KnowledgeDocumentScope.for_tool(self.context)
        globs = [glob for glob in (scope.restricting_glob, path_glob) if glob]
        result = await KnowledgeContentSearch.search(
            self._named(scope, collection),
            query,
            is_regex=is_regex,
            case_sensitive=case_sensitive,
            path_globs=globs,
            offset=offset,
            limits=SEARCH_PAGE_LIMITS,
        )
        allowed = [match for match in result.matches if scope.allows(match.summary)]
        return KnowledgeDocumentToolOutput.search(scope, result.model_copy(update={"matches": allowed}), offset)

    @ToolOptions.of(**_options(RANK_KNOWLEDGE_DOCUMENTS_TOOL))
    async def rank_knowledge_documents(
        self,
        query: Annotated[
            str,
            "What the wanted documents are about, in a few words, e.g. 'supplier contract liability termination'; "
            "no amounts, dates or thresholds.",
        ],
        path_glob: Annotated[str | None, "Only documents whose path in their collection matches this glob."] = None,
        collection: Annotated[
            str | None, "Only this collection, as 'database/collection' the results list it; null for all of them."
        ] = None,
        offset: Annotated[int, "Where the page starts, from a previous result's 'more with offset='."] = 0,
    ) -> str:
        """Ranks every knowledge document by how closely its passages match the meaning of the query, most similar
        first, with ids and its closest passages. It finds documents written in other words or another language than
        the query, such as a German 'Haftungsbeschränkung' for 'liability cap'. A ranking is not a filter: every
        document has a place in it, so judge each one by its path and passages, and read the next page while the last
        documents are still relevant."""
        scope = await KnowledgeDocumentScope.for_tool(self.context)
        globs = [glob for glob in (scope.restricting_glob, path_glob) if glob]
        ranking = await self._rank(self._named(scope, collection), query, globs)
        allowed = [match for match in ranking.matches if scope.allows(match.summary)]
        ranking = ranking.model_copy(update={"matches": allowed})
        return KnowledgeDocumentToolOutput.ranking(scope, ranking, max(offset, 0), RANKING_PAGE_SIZE)

    async def _rank(
        self, collections: list[BucketNamespacePair], query: str, globs: list[str]
    ) -> KnowledgeSemanticRanking:
        """The whole ranking, computed again for every page.

        Tools get no per-run store (`ToolContext` carries no `RunContext`), so a page cannot reuse an earlier call's
        ranking; computing it whole keeps the pages of one query consistent, and costs one listing, one embedding per
        model and one grouped search per database. When the vector store cannot answer, the call fails with a message
        that points the model at the keyword tools, which do not need it.
        """
        try:
            return await KnowledgeSemanticSearch.rank(
                collections,
                query,
                path_globs=globs,
                passages_per_document=RANKING_PASSAGES,
                user=self.context.user,
                budget=KnowledgeSearchBudget(RANKING_TIMEOUT_SECONDS),
            )
        except (KnowledgeSemanticSearchUnavailableError, KnowledgeContentSearchTimeoutError) as unavailable:
            raise RuntimeError(KnowledgeDocumentToolOutput.ranking_unavailable(unavailable)) from unavailable

    @ToolOptions.of(**_options(READ_KNOWLEDGE_DOCUMENT_TOOL))
    async def read_knowledge_document(
        self,
        document_id: Annotated[str, "The document's id, from a listing or a search."],
        start: Annotated[
            int, "The first character to read: a search line's 'at' position, or the 'more with start=' value."
        ] = 0,
    ) -> str:
        """Reads a knowledge document's text, a part at a time: each call returns about 3,000 tokens and says where
        to continue. Use it to answer from one document's full content; to find documents use the other tools. For a
        long document, start at the 'at' position a search gives a matching line instead of reading from the
        beginning."""
        scope = await KnowledgeDocumentScope.for_tool(self.context)
        document = await self._load(scope, document_id, max(start, 0))
        if not scope.allows(document.summary):
            raise LookupError(self._no_access(scope, document_id))
        read = KnowledgeDocumentReadEvent.of(document)
        await self.context.displayer.display_event(read)
        return KnowledgeDocumentToolOutput.excerpt(
            scope, document, read.citation_id if self.context.cite_sources else None
        )

    @staticmethod
    def _named(scope: KnowledgeDocumentRunScope, collection: str | None) -> list[BucketNamespacePair]:
        """The collections a call works on, narrowed before anything is listed, searched or ranked, so pages and
        offsets count that collection only. An empty name means all, as models fill optional arguments with one."""
        collections = scope.pairs_in(collection or None)
        if collection and not collections:
            raise LookupError(KnowledgeDocumentToolOutput.unknown_collection(scope, collection))
        return collections

    @staticmethod
    async def _load(scope: KnowledgeDocumentRunScope, document_id: str, start: int) -> KnowledgeDocument:
        try:
            return await KnowledgeDocumentReader.load_document(
                scope.pairs(), document_id, start, start + READ_CHARACTERS
            )
        except KnowledgeDocumentPendingError as pending:
            raise LookupError(
                f"Document {document_id} is still being ingested and cannot be read yet; try again later."
            ) from pending
        except KnowledgeDocumentNotFoundError as not_found:
            raise LookupError(KnowledgeDocumentTools._no_access(scope, document_id)) from not_found

    @staticmethod
    def _no_access(scope: KnowledgeDocumentRunScope, document_id: str) -> str:
        return (
            f"No access to a document with id {document_id}: it is not among the documents you may read here. "
            f"{scope.describe()} Do not use a document of the same name from elsewhere instead."
        )
