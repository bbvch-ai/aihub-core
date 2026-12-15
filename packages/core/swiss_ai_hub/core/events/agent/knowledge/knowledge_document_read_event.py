from typing import Annotated, ClassVar, Self

from pydantic import Field

from swiss_ai_hub.core.events.agent.display.display_event import DisplayEvent
from swiss_ai_hub.core.generative_ai.citations.citation_id import CitationId
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document import KnowledgeDocument
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class KnowledgeDocumentReadEvent(DisplayEvent):
    """
    One part of a knowledge document the model read with the document tools.

    Displayed so a chat client lists the document as a source the answer can cite, as it lists the documents a
    knowledge search hands the model: `citation_id` is the id that search gives the same document, so a document both
    found and read is one source.
    """

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.knowledge_document_read_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.knowledge_document_read_event.description"
    )

    document_id: Annotated[str, Field(description="The document's id in its knowledge database.")]
    citation_id: Annotated[str, Field(description="The id the answer cites this document by, as [id].")]
    title: Annotated[str, Field(description="The document's title, its file name when it has none.")]
    path: Annotated[str, Field(description="The document's path in its collection.")]
    source: Annotated[str | None, Field(description="The document's storage URI.")] = None
    source_origin: Annotated[
        str | None, Field(description="Where the document came from outside the platform, e.g. its SharePoint URL.")
    ] = None
    content: Annotated[str, Field(description="The text the model read: the part from `start` up to `end`.")]
    start: Annotated[int, Field(description="Offset of the first character read in the document's text.")]
    end: Annotated[int, Field(description="Offset one past the last character read.")]
    text_length: Annotated[int, Field(description="Length of the document's whole text.")]

    @classmethod
    def of(cls, document: KnowledgeDocument) -> Self:
        summary = document.summary
        return cls(
            document_id=summary.id,
            citation_id=CitationId.of(summary.id),
            title=summary.title,
            path=summary.path,
            source=document.source,
            source_origin=document.source_origin,
            content=document.text,
            start=document.start,
            end=document.end,
            text_length=document.text_length,
        )
