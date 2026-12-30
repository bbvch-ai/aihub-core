from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import (
    DocumentMetadataCounts,
    DocumentMetadataFilter,
    DocumentMetadataVerdict,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
    PathDateCounts,
    PathDateRange,
)


class NarrowedListing(BaseModel):
    """A listing after its period and its type and attribute filter, with what each left out.

    Unlike an extraction, which sets a filter aside that leaves out every document and lets the judge decide, a listing
    then holds nothing: no judge follows, so every document would be shown as an answer to a filter none of them meets.
    With a filter, the documents that match come before the unknown ones: in a scope only partly classified, a match
    would otherwise stand pages behind documents nobody can tell anything about.
    """

    documents: Annotated[list[KnowledgeDocumentSummary], Field(description="The documents both keep, matches first.")]
    period: Annotated[PathDateRange | None, Field(description="The period asked for; None for none.")] = None
    path_dates: Annotated[
        PathDateCounts | None, Field(description="What the period left out, and how the listed documents are dated.")
    ] = None
    metadata_filter: Annotated[
        DocumentMetadataFilter | None, Field(description="The types and conditions asked for; None for none.")
    ] = None
    metadata: Annotated[DocumentMetadataCounts | None, Field(description="What the filter did; None without one.")] = (
        None
    )

    @classmethod
    def of(
        cls,
        listing: KnowledgeDocumentListing,
        period: PathDateRange | None,
        metadata_filter: DocumentMetadataFilter | None,
    ) -> Self:
        """CPU-bound, one parse per path: callers in async code run it with `asyncio.to_thread`."""
        path_dates = metadata = None
        if period is not None:
            listing, path_dates = listing.dated_within(period)
        if metadata_filter is not None:
            listing, metadata = listing.with_metadata(metadata_filter, period)
            if metadata.set_aside:
                listing = KnowledgeDocumentListing(documents=[])
            if period is not None and path_dates is not None:
                kept = listing.dated_within(period)[1]
                path_dates = path_dates.model_copy(update={"in_range": kept.in_range, "undated": kept.undated})
        documents = listing.documents
        if metadata_filter is not None:
            documents = sorted(
                documents,
                key=lambda document: metadata_filter.verdict(document, period) is not DocumentMetadataVerdict.MATCH,
            )
        return cls(
            documents=documents,
            period=period,
            path_dates=path_dates,
            metadata_filter=metadata_filter,
            metadata=metadata,
        )
