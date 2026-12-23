from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentType,
    KnowledgeCollectionResolver,
    KnowledgeDocumentListing,
    KnowledgeDocumentSummary,
)

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)


class KnowledgeDocumentRunScope(BaseModel):
    """What one run's document tools may touch: collections the asking user may read, and the profile's glob and
    document types."""

    collections: Annotated[list[KnowledgeDocumentCollection], Field(description="The collections of this run.")]
    restricting_glob: Annotated[
        str | None, Field(description="The profile's glob every path must match; none when it sets none.")
    ] = None
    restricting_types: Annotated[
        list[DocumentType],
        Field(description="The profile's document types; documents of a type next to one or of none stay. Empty: all."),
    ] = []
    strict_types: Annotated[
        bool, Field(description="Only documents classified as one of the types; no related or unclassified one.")
    ] = False
    ignored: Annotated[
        list[KnowledgeReference], Field(description="Referenced collections left out, for the answer to name.")
    ] = []
    refused: Annotated[
        list[str],
        Field(description="Labels of the profile's collections the asking user may not read, for the answer to name."),
    ] = []

    def pairs(self) -> list[BucketNamespacePair]:
        return [entry.collection for entry in self.collections]

    def pairs_in(
        self, identifier: Annotated[str | None, "'database/collection' as the scope lists it; None for all"]
    ) -> list[BucketNamespacePair]:
        """The collections a tool call names; none for an identifier outside the scope, never another collection."""
        if identifier is None:
            return self.pairs()
        return [entry.collection for entry in self.collections if entry.identifier == identifier]

    def identifier_of(self, collection: BucketNamespacePair) -> str:
        entry = next(
            entry for entry in self.collections if KnowledgeCollectionResolver.same(entry.collection, collection)
        )
        return entry.identifier

    def allowed(self, listing: KnowledgeDocumentListing) -> KnowledgeDocumentListing:
        """The listed documents within the profile's glob and types: what any tool or extraction may touch."""
        within_glob = listing.matching_glob(self.restricting_glob) if self.restricting_glob else listing
        return within_glob.of_types(self.restricting_types, self.strict_types)

    def allows(self, document: KnowledgeDocumentSummary) -> bool:
        return bool(self.allowed(KnowledgeDocumentListing.from_summaries([document])).documents)

    def describe(self) -> str:
        """The scope as the model reads it at the top of a tool result, so it never has to guess where it looks."""
        listed = ", ".join(f"{entry.identifier} ({entry.label})" for entry in self.collections)
        restricted = f"; only paths matching '{self.restricting_glob}'" if self.restricting_glob else ""
        types = ", ".join(self.restricting_types)
        widened = "" if self.strict_types else ", a related type or none recorded"
        typed = f"; only documents of type {types}{widened}" if types else ""
        refused = (
            f" Not searched because the user has no access: {', '.join(self.refused)}. The user is already shown which;"
            " do not list them again."
            if self.refused
            else ""
        )
        return f"Collections: {listed}{restricted}{typed}.{refused}"
