from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_counts import DocumentMetadataCounts
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_counts import PathDateCounts
from swiss_ai_hub.core.generative_ai.knowledge_documents.type_boundary_counts import TypeBoundaryCounts


class KnowledgeDocumentSelectionResult(BaseModel):
    """The documents a selection resolved to, cut at the caller's limit."""

    documents: Annotated[
        list[KnowledgeDocumentSummary], Field(description="Selected documents, sorted by collection and path.")
    ]
    truncated: Annotated[bool, Field(description="Whether more documents matched than the limit allowed.")] = False
    path_dates: Annotated[
        PathDateCounts | None,
        Field(description="How the selection's period sorted the documents by their paths; null without a period."),
    ] = None
    metadata: Annotated[
        DocumentMetadataCounts | None,
        Field(description="How the selection's metadata filter sorted the documents; null without a filter."),
    ] = None
    type_boundary: Annotated[
        TypeBoundaryCounts | None,
        Field(description="Documents at the selection's locations the caller's types left out; null without types."),
    ] = None
