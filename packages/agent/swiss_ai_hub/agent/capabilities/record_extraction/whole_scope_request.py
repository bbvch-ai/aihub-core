import asyncio
from typing import Annotated

from llama_index.core.base.llms.types import ChatMessage
from swiss_ai_hub.core.auth import UserIdentity
from swiss_ai_hub.core.displayers import EventDisplayer
from swiss_ai_hub.core.events.agent import ExtractRecordsEvent
from swiss_ai_hub.core.generative_ai import (
    DocumentTypeCatalog,
    InvalidPathPatternError,
    KnowledgeDocumentCriteria,
    KnowledgeDocumentListing,
    KnowledgeDocumentReader,
    KnowledgeDocumentSelection,
    KnowledgeDocumentSummary,
    LLMConfig,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.knowledge_document_run_scope import (
    KnowledgeDocumentRunScope,
)
from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.collection_boundary import CollectionBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_answer import ExtractionRequestAnswer
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_reading import ExtractionRequestReading
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition
from swiss_ai_hub.agent.capabilities.record_extraction.profile_instruction_reading import ProfileInstructionReading
from swiss_ai_hub.agent.capabilities.record_extraction.requested_kind import RequestedKind
from swiss_ai_hub.agent.capabilities.record_extraction.selection_facets import SelectionFacets
from swiss_ai_hub.agent.capabilities.record_extraction.type_boundary import TypeBoundary
from swiss_ai_hub.agent.capabilities.record_extraction.unreadable_profile_instructions_error import (
    UnreadableProfileInstructionsError,
)
from swiss_ai_hub.agent.capabilities.tool_loop.user_text import UserText

_MESSAGES = "agent.record_extraction.request"
_PLACE_FIELDS = ("collection", "path_glob", "path_regex")


class WholeScopeRequest:
    """A request in words read over every document in the profile's scope: the Knowledge Extraction Agent's chat
    message, or the request a model passes to `extract_records`, so both get the same criteria by construction.

    The files the request names replace the places a model made of them, so what is read (or confirmed in a form) is
    what the request names. Only the places it names narrow the scope, so no document is left out for its wording.
    """

    @staticmethod
    async def listing(scope: KnowledgeDocumentRunScope) -> KnowledgeDocumentListing:
        """The documents in scope, within the profile's glob and types, listed once per step and handed to every
        method that reads them."""
        return scope.allowed(await KnowledgeDocumentReader.list_documents(scope.pairs()))

    @staticmethod
    async def read(
        history: list[ChatMessage],
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        llm: LLMConfig,
        instructions: Annotated[str | None, "The profile's instructions in the run's locale"],
        awaiting_sample: bool,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
        widens_period_folders: Annotated[
            bool, "Whether date folders that only repeat the period leave the locations; false for a typed Location"
        ] = False,
        profile_columns: Annotated[str | None, "The columns the profile's table always holds; None for none"] = None,
        user_text: Annotated[
            str | None, "What the user wrote, when the history's words are a model's; None: the history's user turns"
        ] = None,
        written_location: Annotated[
            str | None, "The Location typed into the form, which replaces any collection the conversation named"
        ] = None,
    ) -> ExtractionRequestAnswer | None:
        """The conversation's last message read as a table request, with the collections, folders and years in scope
        to name, and the files that message names in place of the places the model made of them. With
        `widens_period_folders` (the request itself, or a form answer that kept the Location as shown) the reading then
        loses the date folders the model made of the period (ADR 2026_11_21), last, so a named file never makes a
        widened place drop out; a Location the user typed into the form is read as written. Only a folder the user
        wrote as a path stays, which `user_text` tells apart from one a model wrote into the request. The profile's
        columns lead the columns read, so the reading only adds the ones the request names besides them. The condition
        in the profile's instructions is read apart, at the same time; when it cannot be read,
        `UnreadableProfileInstructionsError` stops the request."""
        facets = SelectionFacets.lines(listing.documents, t)
        document_types = "\n".join(
            lines
            for lines in (SelectionFacets.document_types(listing.documents), TypeBoundary.outside_lines(scope))
            if lines
        )
        reading, profile_condition = await asyncio.gather(
            ExtractionRequestReading.ask(
                history,
                scope,
                facets,
                instructions,
                awaiting_sample,
                llm,
                displayer,
                user,
                t,
                document_types=document_types,
                profile_columns=profile_columns,
            ),
            WholeScopeRequest._profile_condition(instructions, document_types, llm, displayer, user, t),
        )
        if profile_condition is None:
            raise UnreadableProfileInstructionsError
        if reading is None:
            return None
        reading = reading.with_profile_columns(profile_columns).model_copy(
            update={"profile_condition": profile_condition}
        )
        if kind := WholeScopeRequest._profile_kind(scope):
            reading = reading.model_copy(update={"document_kind": kind})
        named = WholeScopeRequest._named_files(ExtractionRequestReading.last_request(history), listing)
        if named:
            reading = reading.model_copy(update={"locations": WholeScopeRequest._narrowed(reading, named, listing)})
        message = UserText.turns(history)
        is_typed_location = written_location is not None
        reading = CollectionBoundary.checked(
            reading,
            request=written_location if is_typed_location else ExtractionRequestReading.last_request(history),
            conversation=written_location if is_typed_location else message,
            is_typed_location=is_typed_location,
            named_files=named,
            scope=scope,
            listing=listing,
        )
        reading = reading.with_metadata_the_user_named(message).with_a_conflict_the_user_wrote(message)
        is_another_kind = await RequestedKind.is_another(
            reading.kind_condition, profile_condition.kind_condition, llm, displayer, user, t
        )
        reading = reading.with_a_conflict_the_profile_sets(is_another_kind)
        if not widens_period_folders:
            return reading
        return reading.without_period_folders(message if user_text is None else user_text)

    @staticmethod
    async def _profile_condition(
        instructions: str | None,
        document_types: str,
        llm: LLMConfig,
        displayer: EventDisplayer,
        user: UserIdentity | None,
        t: LocaleHandler,
    ) -> ProfileCondition | None:
        """An empty condition without instructions; None when they could not be read."""
        if not instructions:
            return ProfileCondition()
        return await ProfileInstructionReading.ask(instructions, document_types, llm, displayer, user, t)

    @staticmethod
    def _profile_kind(scope: KnowledgeDocumentRunScope) -> str | None:
        """The kind of document a profile reading exactly one type is about, which the search ranks by instead of
        the request's words: the profile already settled what its documents are."""
        if not scope.strict_types or len(scope.restricting_types) != 1:
            return None
        return DocumentTypeCatalog.type_definition(scope.restricting_types[0]).description

    @staticmethod
    def unmatched(reading: ExtractionRequestAnswer, listing: KnowledgeDocumentListing, t: LocaleHandler) -> list[str]:
        """The notice naming each understood place that holds no document, shown in the form before the user confirms
        it; an invalid pattern is left to the extraction to report."""
        empty = [location for location in reading.locations if WholeScopeRequest._at(listing, location) == []]
        if not empty:
            return []
        places = ", ".join(f"`{location.describe()}`" for location in empty)
        return [t(f"{_MESSAGES}.nothing_at_understood_location", locations=places)]

    @staticmethod
    def extraction_of(
        reading: ExtractionRequestAnswer,
        scope: KnowledgeDocumentRunScope,
        listing: KnowledgeDocumentListing,
        t: LocaleHandler,
        notices: Annotated[list[str] | None, "Notices the caller adds under the table"] = None,
    ) -> ExtractRecordsEvent | str:
        """The extraction of a confirmed reading over the whole scope, or the notice that its places hold nothing. The
        places are taken as confirmed: the user may have widened or changed what the message named."""
        if reading.locations and not WholeScopeRequest._anything_at(listing, reading.locations):
            places = ", ".join(f"`{location.describe()}`" for location in reading.locations)
            facets = SelectionFacets.lines(listing.documents, t)
            return "\n\n".join([t(f"{_MESSAGES}.nothing_at_location", locations=places), *facets])
        return ExtractRecordsEvent(
            selection=reading.selection,
            fields=reading.fields,
            record_kind=reading.record_kind,
            instructions=reading.bounded_rows(t),
            row_terms=reading.row_terms,
            document_terms=reading.document_terms,
            document_condition=reading.bounded_document_condition(t),
            document_kinds=reading.bounded_kinds,
            collections=scope.pairs(),
            notices=list(notices or []),
        )

    @staticmethod
    async def within(
        selection: KnowledgeDocumentSelection,
        locations: list[RequestedLocation],
        scope: KnowledgeDocumentRunScope,
        t: LocaleHandler,
    ) -> KnowledgeDocumentSelection | str:
        """The model's selection at the places the user confirmed, or the notice that those places hold nothing. The
        confirmed Location replaces any collection or path the model set: a model combining it with a file the message
        named selected nothing and reported the confirmed folder as empty."""
        places = [location for location in locations if location.is_place]
        if not places:
            return selection
        listing = await WholeScopeRequest.listing(scope)
        if not WholeScopeRequest._anything_at(listing, places):
            described = ", ".join(f"`{location.describe()}`" for location in places)
            facets = SelectionFacets.lines(listing.documents, t)
            return "\n\n".join([t(f"{_MESSAGES}.nothing_at_location", locations=described), *facets])
        entries = [WholeScopeRequest._at_place(entry, place, listing) for entry in selection.any_of for place in places]
        unique = {entry.model_dump_json(): entry for entry in entries}
        return KnowledgeDocumentSelection(any_of=list(unique.values()))

    @staticmethod
    def _at_place(
        entry: KnowledgeDocumentCriteria, place: RequestedLocation, listing: KnowledgeDocumentListing
    ) -> KnowledgeDocumentCriteria:
        """The entry with the place's collection and path instead of its own. Documents the model chose by id stay
        chosen when they lie at the place; when none do, the whole place is read and the condition decides the rows."""
        ids = sorted(set(entry.document_ids) & WholeScopeRequest._ids_at(listing, place))
        place_fields = {field: getattr(place, field) for field in _PLACE_FIELDS}
        return entry.model_copy(update=place_fields | {"document_ids": ids})

    @staticmethod
    def _named_files(message: str, listing: KnowledgeDocumentListing) -> list[RequestedLocation]:
        """The files the message names, as written paths or by their names in scope."""
        named = RequestedLocation.written_in(message)
        named += RequestedLocation.named_in(message, [document.path for document in listing.documents])
        return list({location.path_glob: location for location in named}.values())

    @staticmethod
    def _narrowed(
        reading: ExtractionRequestAnswer, named: list[RequestedLocation], listing: KnowledgeDocumentListing
    ) -> list[RequestedLocation]:
        """The named files win over the places the reading made of them: a model reads `a/b/x.pdf` as `a/b/**` and
        extracts the whole folder. A place that holds none of the named files is another place the user asked for."""
        files = set().union(*(WholeScopeRequest._ids_at(listing, location) for location in named))
        others = [
            location
            for location in reading.locations
            if location not in named and not files & WholeScopeRequest._ids_at(listing, location)
        ]
        return [*named, *others]

    @staticmethod
    def _anything_at(listing: KnowledgeDocumentListing, locations: list[RequestedLocation]) -> bool:
        """Whether a place holds a document in scope; an invalid pattern is left to the extraction to report."""
        return any(WholeScopeRequest._at(listing, location) != [] for location in locations)

    @staticmethod
    def _at(listing: KnowledgeDocumentListing, location: RequestedLocation) -> list[KnowledgeDocumentSummary] | None:
        """The documents in scope at a place; None for an invalid pattern. A collection outside the scope holds none."""
        matched = listing.in_collection(location.collection) if location.collection else listing
        try:
            matched = matched.matching_glob(location.path_glob) if location.path_glob else matched
            matched = matched.matching_regex(location.path_regex) if location.path_regex else matched
        except InvalidPathPatternError:
            return None
        return matched.documents

    @staticmethod
    def _ids_at(listing: KnowledgeDocumentListing, location: RequestedLocation) -> set[str]:
        return {document.id for document in WholeScopeRequest._at(listing, location) or []}
