from itertools import takewhile
from typing import Annotated

from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.generative_ai import KnowledgeDocumentListing
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_collection import (
    KnowledgeDocumentCollection,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.written_collection import WrittenCollection

_MESSAGES = "agent.record_extraction.request"
# How `KnowledgeCollectionLabel` joins the two names; a user writes either one alone.
_LABEL_SEPARATOR = " / "


class CollectionBoundary:
    """A request for a collection the profile does not read gets nothing read and an answer saying so, rather than a
    table of the profile's other documents that passes for the content of that collection.

    The reading knows only the collections in scope, so for an unknown one a model left the location empty, which
    means every document, or took a collection it knew. It now reports the name, and code decides: a name the message
    clearly calls a collection (`WrittenCollection`) is refused; one that may as well be a type or a topic only gets a
    line saying where the table comes from, so "all contracts" is never refused.
    """

    @staticmethod
    def checked(
        reading: ExtractionRequestAnswer,
        request: Annotated[str, "The message being answered, or the Location typed into the form"],
        conversation: Annotated[str, "What the user wrote, every turn of it"],
        is_typed_location: Annotated[bool, "Whether the request is that Location, where every name is a place"],
        named_files: Annotated[
            list[RequestedLocation], "The files the message names, which stay whatever else it asks"
        ],
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
    ) -> ExtractionRequestAnswer:
        """The reading with only the names the user wrote that match nothing in scope. Once one is refused, only the
        collections, folders and files the user named stay: the model puts a collection it knows in place of the unknown
        one. Only the message being answered refuses: a model still reports the collection of an earlier turn after the
        user moved on from it. A folder or file in scope is no collection: its name counts as known only while the
        wording does not call it one."""
        collections = CollectionBoundary._known_collections(scope)
        paths = CollectionBoundary._known_paths(listing)
        spellings = [WrittenCollection.in_message(name, conversation) for name in reading.outside_collections]
        written = [name for name in dict.fromkeys(spellings) if name]
        listed = [*written, *(name for entry in scope.collections for name in CollectionBoundary._names(entry))]

        def is_outside(name: str) -> bool:
            if WrittenCollection.same_as(name) in collections:
                return False
            return WrittenCollection.same_as(name) not in paths or WrittenCollection.is_called_collection(
                name, conversation, listed
            )

        def is_named(name: str) -> bool:
            if is_typed_location:
                return WrittenCollection.in_message(name, request) is not None
            if WrittenCollection.same_as(name) in paths:
                return WrittenCollection.is_called_collection(name, request, listed)
            return WrittenCollection.is_clear(name, request, listed)

        outside = [name for name in written if is_outside(name)]
        refused = [name for name in outside if is_named(name)]
        update = {"outside_collections": outside, "refused_collections": refused}
        if refused:
            update["locations"] = [
                location
                for location in reading.locations
                if location in named_files
                or CollectionBoundary._is_named_place(location, request, is_typed_location, listed, refused, scope)
            ]
        return reading.model_copy(update=update)

    @staticmethod
    def _is_named_place(
        location: RequestedLocation,
        request: str,
        is_typed_location: bool,
        listed: list[str],
        refused: list[str],
        scope: KnowledgeDocumentRunScope,
    ) -> bool:
        """Whether the request names the location's collection or folder, not a type or supplier called the same, nor
        the refused collection itself."""
        names = [
            name
            for entry in scope.collections
            if entry.identifier == location.collection
            for name in CollectionBoundary._names(entry)
        ]
        folder = CollectionBoundary._folder(location)
        if folder and WrittenCollection.same_as(folder) in {WrittenCollection.same_as(name) for name in refused}:
            folder = None
        if is_typed_location:
            places = [*names, folder] if folder else names
            return any(WrittenCollection.stands_alone(place, request) for place in places)
        if any(WrittenCollection.is_known_named(name, request, listed) for name in names):
            return True
        return folder is not None and WrittenCollection.is_folder_named(folder, request)

    @staticmethod
    def _folder(location: RequestedLocation) -> str | None:
        """The folder the location's glob starts in; None when it starts in none."""
        segments = (location.path_glob or "").removeprefix("**/").strip("/").split("/")
        literal = list(takewhile(lambda segment: segment and not set(segment) & set("*?[]{}"), segments))
        return "/".join(literal) or None

    @staticmethod
    def refusal(reading: ExtractionRequestAnswer, scope: KnowledgeDocumentRunScope, t: LocaleHandler) -> str | None:
        """None when the request may go ahead, also for the places in scope it names next to an unknown collection."""
        if not reading.refused_collections or reading.locations:
            return None
        return CollectionBoundary._nothing_read("outside_collections", reading.refused_collections, scope, t)

    @staticmethod
    def reference_refusal(
        references: Annotated[list[KnowledgeReference], "The collections the user picked with `#`"],
        scope: KnowledgeDocumentRunScope,
        t: LocaleHandler,
    ) -> str | None:
        """The answer when every picked collection lies outside the profile; None when one of them is read. The scope
        also ignores a collection the profile lists but the user may not read, so the answer names both reasons."""
        picked = {f"{reference.database}/{reference.namespace}" for reference in references}
        if not scope.ignored or picked & {entry.identifier for entry in scope.collections}:
            return None
        return CollectionBoundary._nothing_read(
            "outside_references",
            [f"{reference.database}/{reference.namespace}" for reference in scope.ignored],
            scope,
            t,
        )

    @staticmethod
    def lines(reading: ExtractionRequestAnswer, scope: KnowledgeDocumentRunScope, t: LocaleHandler) -> list[str]:
        """What a table made anyway has to say: which named collection it leaves out, or may have been meant."""
        if not reading.outside_collections:
            return []
        places = ", ".join(f"`{location.describe()}`" for location in reading.locations)
        key = "outside_collections_left_out" if reading.refused_collections else "outside_collections_unclear"
        return [
            t(
                f"{_MESSAGES}.{key}",
                requested=CollectionBoundary._quoted(reading.outside_collections),
                places=places or CollectionBoundary._labels(scope),
            )
        ]

    @staticmethod
    def _nothing_read(key: str, names: list[str], scope: KnowledgeDocumentRunScope, t: LocaleHandler) -> str:
        return t(
            f"{_MESSAGES}.{key}",
            requested=CollectionBoundary._quoted(names),
            allowed=CollectionBoundary._labels(scope),
        )

    @staticmethod
    def _known_collections(scope: KnowledgeDocumentRunScope) -> set[str]:
        """The names of the collections and databases in scope."""
        names = {name for entry in scope.collections for name in CollectionBoundary._names(entry)}
        names |= {entry.identifier.split("/", 1)[0] for entry in scope.collections}
        names |= {entry.label.partition(_LABEL_SEPARATOR)[0] for entry in scope.collections}
        return {WrittenCollection.same_as(name) for name in names} - {""}

    @staticmethod
    def _known_paths(listing: KnowledgeDocumentListing) -> set[str]:
        """The names of the folders and files in scope, which the user may mean instead."""
        names: set[str] = set()
        for path in {document.path for document in listing.documents}:
            segments = path.split("/")
            names.update(segments, ("/".join(segments[: end + 1]) for end in range(len(segments))))
            names.add(segments[-1].rpartition(".")[0])
        return {WrittenCollection.same_as(name) for name in names} - {""}

    @staticmethod
    def _names(entry: KnowledgeDocumentCollection) -> list[str]:
        display_name = entry.label.partition(_LABEL_SEPARATOR)[-1] or entry.label
        return list(dict.fromkeys([entry.identifier, entry.identifier.rsplit("/", 1)[-1], entry.label, display_name]))

    @staticmethod
    def _labels(scope: KnowledgeDocumentRunScope) -> str:
        return ", ".join(entry.label for entry in scope.collections)

    @staticmethod
    def _quoted(names: list[str]) -> str:
        return ", ".join(f"`{name.replace('`', '')}`" for name in names)
