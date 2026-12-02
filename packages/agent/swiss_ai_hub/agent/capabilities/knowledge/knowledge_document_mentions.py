import asyncio
import re
import unicodedata
from pathlib import PurePosixPath
from typing import Annotated, ClassVar

from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.generative_ai import KnowledgeCollectionResolver, KnowledgeDocumentReader

_SEPARATORS = re.compile(r"[\s_\-]+")


class KnowledgeDocumentMentions:
    """The documents of the searched collections whose file name the question contains, such as "test 1" in
    "read file test 1". Such a question names the document it means but says nothing about its content, so a search by
    meaning alone finds it only by chance.

    Names are compared case- and accent-insensitively with spaces, underscores and hyphens treated alike, and only as
    whole words, so "test 1" is not found in "test 10". A name shorter than three characters is too likely to occur in
    a question by accident.
    """

    MINIMUM_NAME_LENGTH: ClassVar[int] = 3

    @staticmethod
    async def in_question(
        references: Annotated[list[KnowledgeReference], "Collections the asking user may read"],
        question: str,
    ) -> list[tuple[KnowledgeReference, str]]:
        """Each named document's id with the collection it is in."""
        normalized_question = KnowledgeDocumentMentions._normalized(question)
        pairs = [await asyncio.to_thread(KnowledgeCollectionResolver.pair_of, reference) for reference in references]
        by_collection = {
            (pair.bucket_name, pair.namespace_name): reference
            for pair, reference in zip(pairs, references, strict=True)
        }
        listing = await KnowledgeDocumentReader.list_documents(pairs)
        return [
            (by_collection[(summary.collection.bucket_name, summary.collection.namespace_name)], summary.id)
            for summary in listing.documents
            if KnowledgeDocumentMentions._names(normalized_question, summary.filename)
        ]

    @staticmethod
    def _names(normalized_question: str, filename: str) -> bool:
        candidates = {KnowledgeDocumentMentions._normalized(name) for name in (filename, PurePosixPath(filename).stem)}
        return any(
            len(name) >= KnowledgeDocumentMentions.MINIMUM_NAME_LENGTH
            and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", normalized_question)
            for name in candidates
        )

    @staticmethod
    def _normalized(text: str) -> str:
        without_accents = "".join(
            character for character in unicodedata.normalize("NFKD", text) if not unicodedata.combining(character)
        )
        return _SEPARATORS.sub(" ", without_accents.casefold()).strip()
