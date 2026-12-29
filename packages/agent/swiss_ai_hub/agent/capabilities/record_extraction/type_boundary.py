from swiss_ai_hub.core.generative_ai import DocumentMetadataFilter, DocumentType
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer


class TypeBoundary:
    """A request that asks only for document types the profile does not read gets nothing read and an answer naming
    the types it reads, rather than a table of the profile's types it never asked for.

    The reading is shown the types outside the boundary as well (`outside_lines`), so "all invoices" in a contracts
    profile reads as invoices instead of as no type at all; the user's words must still name the type
    (`with_metadata_the_user_named`). A request naming any type the profile reads goes ahead, since the boundary
    already keeps the others out.
    """

    @staticmethod
    def outside_lines(scope: KnowledgeDocumentRunScope) -> str:
        """One line per catalog type the profile does not read, after the types in scope the reading may name."""
        if not scope.restricting_types:
            return ""
        boundary = DocumentMetadataFilter(types=scope.restricting_types, strict=scope.strict_types)
        outside = [kind for kind in DocumentType if kind is not DocumentType.OTHER and not boundary.allows_type(kind)]
        return "\n".join(f"- {kind.value} (none in scope: this agent does not read it): -" for kind in outside)

    @staticmethod
    def refusal(reading: ExtractionRequestAnswer, scope: KnowledgeDocumentRunScope, t: LocaleHandler) -> str | None:
        """The answer to a request naming only types outside the boundary; None when it may go ahead."""
        if not scope.restricting_types or not reading.document_types:
            return None
        boundary = DocumentMetadataFilter(types=scope.restricting_types, strict=scope.strict_types)
        if any(boundary.allows_type(kind) for kind in reading.document_types):
            return None
        return t(
            "agent.record_extraction.request.outside_types",
            requested=TypeBoundary.names(reading.document_types),
            allowed=TypeBoundary.names(scope.restricting_types),
        )

    @staticmethod
    def names(kinds: list[DocumentType]) -> str:
        """The types as a message names them, e.g. "invoice, credit note"."""
        return ", ".join(kind.value.replace("_", " ") for kind in kinds)
