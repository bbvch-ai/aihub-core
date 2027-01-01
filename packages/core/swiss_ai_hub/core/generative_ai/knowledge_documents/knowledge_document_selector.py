import asyncio
import logging
from typing import Annotated

from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_counts import DocumentMetadataCounts
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_filter import DocumentMetadataFilter
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_content_search import KnowledgeContentSearch
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_content_search_timeout_error import (
    KnowledgeContentSearchTimeoutError,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_criteria import KnowledgeDocumentCriteria
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_listing import KnowledgeDocumentListing
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_reader import KnowledgeDocumentReader
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection import (
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection_result import (
    KnowledgeDocumentSelectionResult,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_search_budget import KnowledgeSearchBudget
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn

logger = logging.getLogger(__name__)

type _DocumentKey = tuple[str, str, str]


class KnowledgeDocumentSelector:
    """Resolves a `KnowledgeDocumentSelection` to the documents it describes, within the caller's collections and glob.

    The same trust rule as `KnowledgeDocumentReader` applies: `collections`, `restricting_glob` and `restricting_types`
    come from the caller and are never a model's arguments, while the selection may be. Both are applied before any
    criterion, so a selection can only narrow what the caller allows, whatever its own globs, ids or types say.

    One deadline covers the listing and every content query, and a content query is one id-only scan per collection, so
    resolving a broad selection costs the same as a narrow one: the caller learns how many documents match before
    anything is loaded or extracted. The selection's period and then its metadata filter are applied last, to the union
    of its entries, so `limit` and `truncated` count what they keep.
    """

    @staticmethod
    @trace_fn
    async def resolve(
        collections: Annotated[list[BucketNamespacePair], "Collections the caller may read; nothing else is selected"],
        selection: Annotated[KnowledgeDocumentSelection, "The documents to pick, as a model described them"],
        limit: Annotated[int, "The most documents to return; more matches set `truncated`"],
        restricting_glob: Annotated[str | None, "Glob every selected path must match, set by the caller"] = None,
        timeout_seconds: Annotated[float, "Time budget for the listing and every content query together"] = 20.0,
        restricting_types: Annotated[
            list[DocumentType] | None, "Types every selected document must have, or be next to, or be unknown"
        ] = None,
        strict_types: Annotated[bool, "Only documents classified as one of `restricting_types`"] = False,
        named_limit: Annotated[
            int | None, "The most documents the selection may grow to by names found in texts; None for no limit"
        ] = None,
    ) -> KnowledgeDocumentSelectionResult:
        budget = KnowledgeSearchBudget(timeout_seconds)
        listing = await KnowledgeDocumentReader.list_documents(collections, budget)
        if restricting_glob:
            listing = listing.matching_glob(restricting_glob)
        listing = listing.of_types(restricting_types or [], strict_types)
        selected: dict[_DocumentKey, KnowledgeDocumentSummary] = {}
        for criteria in selection.any_of:
            documents = await KnowledgeDocumentSelector._matching(
                collections,
                listing.in_collection(criteria.collection) if criteria.collection else listing,
                criteria,
                restricting_glob,
                budget,
            )
            selected.update((document.key, document) for document in documents)
        listing = KnowledgeDocumentListing.from_summaries(list(selected.values()))
        path_dates = None
        if selection.path_date_range is not None:
            listing, path_dates = await asyncio.to_thread(listing.dated_within, selection.path_date_range)
        metadata = None
        if selection.metadata_filter is not None:
            listing, metadata = await KnowledgeDocumentSelector._with_metadata(
                listing, selection.metadata_filter, selection.path_date_range, named_limit, budget
            )
        ordered = listing.documents
        return KnowledgeDocumentSelectionResult(
            documents=ordered[:limit], truncated=len(ordered) > limit, path_dates=path_dates, metadata=metadata
        )

    @staticmethod
    async def _matching(
        collections: list[BucketNamespacePair],
        listing: KnowledgeDocumentListing,
        criteria: KnowledgeDocumentCriteria,
        restricting_glob: str | None,
        budget: KnowledgeSearchBudget,
    ) -> list[KnowledgeDocumentSummary]:
        if criteria.path_glob:
            listing = listing.matching_glob(criteria.path_glob)
        if criteria.path_regex:
            listing = listing.matching_regex(criteria.path_regex)
        if criteria.document_ids:
            wanted = set(criteria.document_ids)
            listing = listing.model_copy(update={"documents": [doc for doc in listing.documents if doc.id in wanted]})
        if criteria.content_query is None or not listing.documents:
            return listing.documents
        globs = [glob for glob in (restricting_glob, criteria.path_glob) if glob]
        matching = await KnowledgeContentSearch.matching_ids(
            collections, criteria.content_query, budget, is_regex=criteria.content_is_regex, path_globs=globs
        )
        return [document for document in listing.documents if document.key in matching]

    @staticmethod
    async def _with_metadata(
        listing: KnowledgeDocumentListing,
        metadata_filter: DocumentMetadataFilter,
        period: PathDateRange | None,
        named_limit: int | None,
        budget: KnowledgeSearchBudget,
    ) -> tuple[KnowledgeDocumentListing, DocumentMetadataCounts]:
        """The filter, with the texts of the documents it excludes by a party's name alone searched for that name: a
        franchise receipt is recorded under its operator, an invoice under the agency it is billed to (private#630).

        What the search cannot add leaves the filter as it is, and the counts say so: a slow search, or a name so
        common that the documents it adds would push the request over the limit and nothing would be read."""
        narrowed, counts = await asyncio.to_thread(listing.with_metadata, metadata_filter, period)
        if not counts.excluded_by_name:
            return narrowed, counts
        try:
            named = await KnowledgeDocumentSelector._named_in_text(listing, metadata_filter, period, budget)
        except KnowledgeContentSearchTimeoutError:
            logger.warning("Names of %d documents not searched in their text in time", counts.excluded_by_name)
            return narrowed, counts.model_copy(update={"names_unsearched": True})
        if not named:
            return narrowed, counts
        if named_limit is not None and counts.matched + counts.unknown + len(named) > named_limit:
            return narrowed, counts.model_copy(update={"named_beyond_limit": len(named)})
        return await asyncio.to_thread(listing.with_metadata, metadata_filter, period, named)

    @staticmethod
    async def _named_in_text(
        listing: KnowledgeDocumentListing,
        metadata_filter: DocumentMetadataFilter,
        period: PathDateRange | None,
        budget: KnowledgeSearchBudget,
    ) -> frozenset[_DocumentKey]:
        """The documents excluded by names alone whose text contains one of the names of every such condition."""
        unmet = {
            document: names
            for document, names in (
                (document.key, metadata_filter.unmet_names(document, period)) for document in listing.documents
            )
            if names
        }
        collections = {document.key[:2]: document.collection for document in listing.documents if document.key in unmet}
        patterns = list(
            dict.fromkeys(pattern for names in unmet.values() for name in names for pattern in name.name_patterns())
        )
        found = await asyncio.gather(
            *(
                KnowledgeContentSearch.matching_ids(list(collections.values()), pattern, budget, is_regex=True)
                for pattern in patterns
            )
        )
        named = dict(zip(patterns, found, strict=True))
        return frozenset(
            document
            for document, names in unmet.items()
            if all(any(document in named[pattern] for pattern in name.name_patterns()) for name in names)
        )
