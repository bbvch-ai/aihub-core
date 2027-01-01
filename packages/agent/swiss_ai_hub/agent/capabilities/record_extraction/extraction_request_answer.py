from typing import Annotated, Self, override

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema
from swiss_ai_hub.core.generative_ai import DocumentMetadataFilter, KnowledgeDocumentSelection
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.record_extraction.document_condition_text import DocumentConditionText
from swiss_ai_hub.agent.capabilities.record_extraction.extraction_request_plain_answer import (
    ExtractionRequestPlainAnswer,
)
from swiss_ai_hub.agent.capabilities.record_extraction.profile_condition import ProfileCondition


class ExtractionRequestAnswer(ExtractionRequestPlainAnswer):
    """A chat message read as a table request over the profile's whole scope: the columns, which rows to keep, the
    places the user named, and the terms that order the documents. Strict structured output requires every field, so
    each has a value for "none"; the terms come last, so an output cut short loses only them."""

    row_terms: Annotated[
        str | None, Field(description="Words or a regular expression the lines holding the wanted rows contain.")
    ]
    document_terms: Annotated[
        str | None,
        Field(description="Words or a regular expression the documents holding wanted rows contain, e.g. a supplier."),
    ]
    profile_condition: Annotated[
        SkipJsonSchema[ProfileCondition | None],
        Field(
            description="The condition the profile's instructions set, joined to the request's by code. Left out of "
            "the schema, so the model reading the request cannot write it."
        ),
    ] = None
    refused_collections: Annotated[
        SkipJsonSchema[list[str]],
        Field(
            description="The outside collections the message clearly calls a collection. Set by code "
            "(`CollectionBoundary`), left out of the schema."
        ),
    ] = []

    @classmethod
    def without_terms(cls, plain: ExtractionRequestPlainAnswer) -> Self:
        return cls(**plain.model_dump(), row_terms=None, document_terms=None)

    @property
    @override
    def selection(self) -> KnowledgeDocumentSelection:
        """The request's selection, narrowed by the profile's types and values."""
        return super().selection.model_copy(update={"metadata_filter": self.bounded_filter})

    @override
    def without_period_folders(self, message: Annotated[str, "What the user wrote, every turn of it"]) -> Self:
        """Next to a refused collection, a place that would widen to every document stays: the user named it, and
        without a place the whole request is refused."""
        widened = super().without_period_folders(message)
        return self if self.refused_collections and not widened.locations else widened

    def with_a_conflict_the_profile_sets(
        self,
        is_another_kind: Annotated[
            bool | None, "Whether the kind the request names is another than the profile's; None when a side names none"
        ],
    ) -> Self:
        """No conflict on something the profile's instructions leave open; without them there is none to show. Two
        kinds no document can both be are one even when the model that read the request saw none."""
        profile = self.profile_condition
        if profile is None:
            return self
        for conflict in (self.profile_conflict, self.kind_condition if is_another_kind else None):
            if conflict and profile.can_be_contradicted_by(conflict, self.kind_condition, is_another_kind):
                return self.model_copy(update={"profile_conflict": conflict})
        return self.model_copy(update={"profile_conflict": None})

    @property
    def bounded_filter(self) -> DocumentMetadataFilter | None:
        """The request's types and values and the profile's, all of which must hold."""
        profile = self.profile_condition
        if profile is None:
            return self.metadata_filter
        return DocumentMetadataFilter.of(
            profile.allowed_types(self.document_types) or profile.document_types,
            [*profile.attribute_conditions, *self.attribute_conditions],
        )

    @property
    def bounded_kinds(self) -> list[str]:
        """The kind of document the request names and the one the profile does; a document must be of both."""
        profile_kind = self.profile_condition.kind_condition if self.profile_condition else None
        kinds = {kind.casefold(): kind for kind in (profile_kind, self.kind_condition) if kind}
        return list(reversed(kinds.values()))

    def bounded_document_condition(self, t: LocaleHandler) -> str | None:
        """Both document conditions in words, as the judge reads them. A side stated only as recorded values is put
        into words too: the judge reads those values itself only while no condition is written."""
        profile = self.profile_condition
        if profile is None or not (profile.document_condition or profile.attribute_conditions):
            return self.document_condition
        requested, fixed = (
            side.document_condition
            or DocumentConditionText.of(None, None, t, DocumentMetadataFilter.of([], side.attribute_conditions))
            for side in (self, profile)
        )
        return self._joined(requested, fixed, t)

    def bounded_rows(self, t: LocaleHandler) -> str | None:
        return self._joined(self.instructions, self.profile_condition.rows if self.profile_condition else None, t)

    @staticmethod
    def _joined(requested: str | None, fixed: str | None, t: LocaleHandler) -> str | None:
        """One sentence saying that both must hold: two conditions merely listed read as alternatives."""
        if requested and fixed:
            return t("agent.record_extraction.request.both_conditions", requested=requested, profile=fixed)
        return requested or fixed
