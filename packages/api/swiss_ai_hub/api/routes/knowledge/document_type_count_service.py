from collections import Counter

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.generative_ai import BucketNamespacePair, DocumentType, KnowledgeDocumentReader

from swiss_ai_hub.api.routes.knowledge.dto.document_type_count_dto import DocumentTypeCountDTO


class DocumentTypeCountService:
    """How many documents of some collections ingestion classified as each type, so a profile can pick one it holds."""

    @staticmethod
    async def counts(collections: list[BucketNamespacePair], access: AccessChecker) -> list[DocumentTypeCountDTO]:
        """Only the collections the user may read are counted. `OTHER` and a type the catalog no longer holds count as
        no type, as the agents read them; the typed come first, most documents first."""
        readable = [
            pair
            for pair in collections
            if access.has_access_to_knowledge_namespace(pair.bucket_name, pair.namespace_name)
        ]
        if not readable:
            return []
        listing = await KnowledgeDocumentReader.list_documents(readable)
        counts = Counter(DocumentTypeCountService._type_of(document.document_type) for document in listing.documents)
        typed = sorted(
            (DocumentTypeCountDTO(document_type=kind, count=count) for kind, count in counts.items() if kind),
            key=lambda entry: (-entry.count, entry.document_type or ""),
        )
        untyped = [DocumentTypeCountDTO(document_type=None, count=counts[None])] if counts[None] else []
        return typed + untyped

    @staticmethod
    def _type_of(document_type: str | None) -> str | None:
        if document_type not in DocumentType or document_type == DocumentType.OTHER:
            return None
        return document_type
