from typing import Annotated, Self

from pydantic import BaseModel, Field

from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary


class TypeBoundaryCounts(BaseModel):
    """Documents at a request's locations that a profile's document types leave out, so the answer can say what the
    profile never reads instead of leaving them out unnoticed."""

    unclassified: Annotated[int, Field(ge=0, description="Left out because no type was recorded for them.")] = 0
    other_type: Annotated[int, Field(ge=0, description="Left out because they were recorded as another type.")] = 0

    @property
    def total(self) -> int:
        return self.unclassified + self.other_type

    @classmethod
    def of(cls, documents: list[KnowledgeDocumentSummary]) -> Self:
        unclassified = sum(1 for document in documents if not document.document_type)
        return cls(unclassified=unclassified, other_type=len(documents) - unclassified)
