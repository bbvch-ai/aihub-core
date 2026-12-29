from collections import Counter
from typing import Annotated, Self

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import DocumentType, DocumentTypeCatalog, KnowledgeDocumentSummary


class RecordedTypes(BaseModel):
    """The types ingestion recorded for some documents, for a model to write a metadata filter against.

    `OTHER` and a type the catalog no longer holds count as no type, as the filter treats them: asking for one never
    gives a match. A document counts under each of its types, since the filter matches a secondary type too.
    """

    counts: Annotated[dict[DocumentType, int], Field(description="Documents per type, the most frequent first.")]
    unrecorded: Annotated[int, Field(ge=0, description="Documents without a type to filter by.")]

    @classmethod
    def of(cls, documents: list[KnowledgeDocumentSummary]) -> Self:
        recorded = [types for types in map(cls._filterable, documents) if types]
        counts = Counter(kind for types in recorded for kind in types)
        return cls(counts=dict(counts.most_common()), unrecorded=len(documents) - len(recorded))

    @staticmethod
    def attributes(kind: DocumentType) -> str:
        """Read from the catalog, so a type added to it reaches the model without a change here."""
        return ", ".join(definition.key for definition in DocumentTypeCatalog.applicable(kind)) or "-"

    @staticmethod
    def _filterable(document: KnowledgeDocumentSummary) -> list[DocumentType]:
        """None when the primary type is none to filter by, whatever its secondary types: the filter then takes the
        document for unclassified."""
        if document.document_type not in DocumentType or document.document_type == DocumentType.OTHER:
            return []
        names = dict.fromkeys([document.document_type, *document.document_types])
        return [DocumentType(name) for name in names if name in DocumentType and name != DocumentType.OTHER]
