import asyncio
from typing import Annotated

from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_content_search import KnowledgeContentSearch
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
from swiss_ai_hub.core.generative_ai.knowledge_documents.type_boundary_counts import TypeBoundaryCounts
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn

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
    ) -> KnowledgeDocumentSelectionResult:
        budget = KnowledgeSearchBudget(timeout_seconds)
        listing = await KnowledgeDocumentReader.list_documents(collections, budget)
        if restricting_glob:
            listing = listing.matching_glob(restricting_glob)
        within_glob = listing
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
            selected.update((KnowledgeDocumentSelector._key(document), document) for document in documents)
        listing = KnowledgeDocumentListing.from_summaries(list(selected.values()))
        path_dates = None
        if selection.path_date_range is not None:
            listing, path_dates = await asyncio.to_thread(listing.dated_within, selection.path_date_range)
        metadata = None
        if selection.metadata_filter is not None:
            listing, metadata = await asyncio.to_thread(
                listing.with_metadata, selection.metadata_filter, selection.path_date_range
            )
        ordered = listing.documents
        return KnowledgeDocumentSelectionResult(
            documents=ordered[:limit],
            truncated=len(ordered) > limit,
            path_dates=path_dates,
            metadata=metadata,
            type_boundary=KnowledgeDocumentSelector._type_boundary(within_glob, listing, selection)
            if restricting_types
            else None,
        )

    @staticmethod
    def _type_boundary(
        within_glob: Annotated[KnowledgeDocumentListing, "The documents before the caller's types applied"],
        allowed: Annotated[KnowledgeDocumentListing, "The documents the caller's types allow"],
        selection: KnowledgeDocumentSelection,
    ) -> TypeBoundaryCounts:
        """The documents the types left out at the selection's locations. Matched by collection and path only: a
        content query would cost a scan per collection for documents that are never read."""
        allowed_keys = {KnowledgeDocumentSelector._key(document) for document in allowed.documents}
        left_out = within_glob.model_copy(
            update={
                "documents": [
                    document
                    for document in within_glob.documents
                    if KnowledgeDocumentSelector._key(document) not in allowed_keys
                ]
            }
        )
        located: dict[_DocumentKey, KnowledgeDocumentSummary] = {}
        for criteria in selection.any_of:
            at_location = left_out.in_collection(criteria.collection) if criteria.collection else left_out
            for document in KnowledgeDocumentSelector._at_location(at_location, criteria):
                located[KnowledgeDocumentSelector._key(document)] = document
        return TypeBoundaryCounts.of(list(located.values()))

    @staticmethod
    def _at_location(
        listing: KnowledgeDocumentListing, criteria: KnowledgeDocumentCriteria
    ) -> list[KnowledgeDocumentSummary]:
        if criteria.path_glob:
            listing = listing.matching_glob(criteria.path_glob)
        if criteria.path_regex:
            listing = listing.matching_regex(criteria.path_regex)
        if criteria.document_ids:
            wanted = set(criteria.document_ids)
            return [document for document in listing.documents if document.id in wanted]
        return listing.documents

    @staticmethod
    async def _matching(
        collections: list[BucketNamespacePair],
        listing: KnowledgeDocumentListing,
        criteria: KnowledgeDocumentCriteria,
        restricting_glob: str | None,
        budget: KnowledgeSearchBudget,
    ) -> list[KnowledgeDocumentSummary]:
        listing = listing.model_copy(update={"documents": KnowledgeDocumentSelector._at_location(listing, criteria)})
        if criteria.content_query is None or not listing.documents:
            return listing.documents
        globs = [glob for glob in (restricting_glob, criteria.path_glob) if glob]
        matching = await KnowledgeContentSearch.matching_ids(
            collections, criteria.content_query, budget, is_regex=criteria.content_is_regex, path_globs=globs
        )
        return [document for document in listing.documents if KnowledgeDocumentSelector._key(document) in matching]

    @staticmethod
    def _key(document: KnowledgeDocumentSummary) -> _DocumentKey:
        return document.collection.bucket_name, document.collection.namespace_name, document.id
