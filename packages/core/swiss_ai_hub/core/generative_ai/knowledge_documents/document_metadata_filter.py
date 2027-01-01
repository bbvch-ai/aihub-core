from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from swiss_ai_hub.core.generative_ai.document.classification.document_attribute import DocumentAttribute
from swiss_ai_hub.core.generative_ai.document.classification.document_type import DocumentType
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_attribute_condition import (
    DocumentAttributeCondition,
)
from swiss_ai_hub.core.generative_ai.knowledge_documents.document_metadata_verdict import DocumentMetadataVerdict
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_summary import KnowledgeDocumentSummary
from swiss_ai_hub.core.generative_ai.knowledge_documents.path_date_range import PathDateRange

_RELATED_TYPES: frozenset[frozenset[DocumentType]] = frozenset(
    frozenset(pair)
    for pair in (
        (DocumentType.INVOICE, DocumentType.CREDIT_NOTE),
        (DocumentType.INVOICE, DocumentType.OFFER),
        (DocumentType.INVOICE, DocumentType.RECEIPT),
        (DocumentType.OFFER, DocumentType.ORDER),
        (DocumentType.CONTRACT, DocumentType.POLICY),
        (DocumentType.CONTRACT, DocumentType.SERVICE_LEVEL_AGREEMENT),
    )
)


class DocumentMetadataFilter(BaseModel):
    """The documents a request wants by the type and attributes ingestion classified them with (#2348).

    Matched by code against the stored values, never by a model, and never narrowing on doubt: a document that was not
    classified, whose value is empty, whose type is next to a wanted one or whose text only resembles the wanted one is
    unknown and kept, so the judge reads it. A document counts as a type when that is its primary or one of its
    secondary types.

    `strict` is a profile's choice of exactly its types: a related type, an unclassified document and `OTHER` are then
    excluded instead of unknown, so nothing is opened only to judge its type.
    """

    types: Annotated[
        list[DocumentType], Field(description="The document is one of these types; empty when any type counts.")
    ] = []
    strict: Annotated[
        bool, Field(description="Only documents classified as one of `types`; no related or unclassified document.")
    ] = False
    conditions: Annotated[
        list[DocumentAttributeCondition], Field(description="Every condition must hold for the document to match.")
    ] = []

    @model_validator(mode="after")
    def _states_something(self) -> Self:
        if not self.types and not self.conditions:
            raise ValueError("a metadata filter needs a type or a condition")
        return self

    @classmethod
    def of(
        cls, types: list[DocumentType], conditions: Annotated[list[DocumentAttributeCondition], "As a model wrote them"]
    ) -> Self | None:
        """The filter of the readable conditions, or None when nothing readable is left."""
        readable = [condition for condition in (c.readable() for c in conditions) if condition is not None]
        return cls(types=list(dict.fromkeys(types)), conditions=readable) if types or readable else None

    def verdict(
        self,
        document: KnowledgeDocumentSummary,
        period: Annotated[PathDateRange | None, "The request's period, matched against the document's own date"] = None,
    ) -> DocumentMetadataVerdict:
        """The request's period applies to the document's own date as well as to its path. A type without such a date
        is unknown for it rather than excluded: the period is the request's, not a condition on that type. `OTHER` and
        a type the catalog no longer holds count as unclassified: a backfill re-classifies them once a type is added."""
        if document.document_type not in DocumentType or document.document_type == DocumentType.OTHER:
            return DocumentMetadataVerdict.EXCLUDED if self.strict and self.types else DocumentMetadataVerdict.UNKNOWN
        verdicts = [self._type_verdict(document), *(condition.verdict(document) for condition in self.conditions)]
        if period is not None:
            dated = DocumentAttributeCondition(
                attribute=DocumentAttribute.DATE,
                at_least=period.start.isoformat() if period.start else None,
                at_most=period.end.isoformat() if period.end else None,
            )
            verdicts.append(dated.verdict(document))
        return DocumentMetadataVerdict.combined(verdicts)

    def unmet_names(
        self,
        document: KnowledgeDocumentSummary,
        period: Annotated[PathDateRange | None, "The request's period, as `verdict` takes it"] = None,
    ) -> list[DocumentAttributeCondition]:
        """The conditions on a party's name that alone exclude the document; empty when it is kept, or when its type,
        its date or another value excludes it as well, since finding the name in its text would then change nothing."""
        unmet = [
            condition
            for condition in self.conditions
            if condition.definition.names_a_party and condition.verdict(document) is DocumentMetadataVerdict.EXCLUDED
        ]
        others = self.model_copy(
            update={"conditions": [condition for condition in self.conditions if condition not in unmet]}
        )
        if not unmet or others.verdict(document, period) is DocumentMetadataVerdict.EXCLUDED:
            return []
        return unmet

    def allows_type(self, document_type: DocumentType) -> bool:
        """Whether a document of this type is kept: of a wanted type, of one next to it, or with no type filter."""
        if not self.types or document_type in self.types:
            return True
        if self.strict:
            return False
        return any(document_type in pair and pair & set(self.types) for pair in _RELATED_TYPES)

    def _type_verdict(self, document: KnowledgeDocumentSummary) -> DocumentMetadataVerdict:
        """A type next to a wanted one is unknown rather than excluded: classification mixes them up in practice (a
        self-billed invoice stored as a credit note, a pro-forma invoice as an offer, general terms as a policy), so
        the judge decides on the document itself."""
        if not self.types:
            return DocumentMetadataVerdict.MATCH
        types = {document.document_type, *document.document_types}
        if types & set(self.types):
            return DocumentMetadataVerdict.MATCH
        related = {pair for pair in _RELATED_TYPES if pair & set(self.types)}
        if not self.strict and any(pair & types for pair in related):
            return DocumentMetadataVerdict.UNKNOWN
        return DocumentMetadataVerdict.EXCLUDED
