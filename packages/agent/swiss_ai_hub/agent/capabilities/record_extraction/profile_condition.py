from typing import Annotated, Self

from pydantic import BaseModel, Field, field_validator
from swiss_ai_hub.core.generative_ai import (
    DocumentAttributeCondition,
    DocumentMetadataFilter,
    DocumentType,
    DocumentTypeCatalog,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.record_extraction.document_condition_text import DocumentConditionText
from swiss_ai_hub.agent.capabilities.record_extraction.read_conditions import ReadConditions


class ProfileCondition(BaseModel):
    """The condition a profile's instructions set for every request, read without the chat message.

    Read next to a message that names another supplier, a model drops the profile's supplier, so the condition is read
    on its own and joined to the request's by code: a message can narrow it, never replace it."""

    document_condition: Annotated[
        str | None,
        Field(
            description="Which documents count, in the instructions' own words, such as a supplier, a party, a number "
            "or a status, e.g. 'only the contracts with Hooli'; null when the instructions limit no documents."
        ),
    ] = None
    document_types: Annotated[
        list[DocumentType],
        Field(description="The types of document the instructions limit the agent to; empty when they limit none."),
    ] = []
    attribute_conditions: Annotated[
        list[DocumentAttributeCondition],
        Field(
            description="The same condition on a document's recorded values, e.g. parties containing 'Hooli'; empty "
            "when none fits. Each stays in document_condition in words as well."
        ),
    ] = []
    rows: Annotated[
        str | None,
        Field(
            description="Which rows to keep, in the instructions' own words, e.g. 'only hardware positions'; null "
            "when the instructions limit no rows."
        ),
    ] = None

    @field_validator("document_types", mode="before")
    @classmethod
    def known_types_only(cls, names: object) -> object:
        return ReadConditions.known_types(names)

    @field_validator("attribute_conditions", mode="before")
    @classmethod
    def known_attributes_only(cls, conditions: object) -> object:
        return ReadConditions.known_attributes(conditions)

    @property
    def is_empty(self) -> bool:
        return not (self.document_condition or self.metadata_filter or self.rows)

    @property
    def metadata_filter(self) -> DocumentMetadataFilter | None:
        return DocumentMetadataFilter.of(self.document_types, self.attribute_conditions)

    def as_stated_in(self, instructions: Annotated[str, "The profile's instructions"]) -> Self:
        """Only the types the instructions name and the conditions on whole documents, as for a request."""
        return self.model_copy(
            update={
                "document_types": [
                    kind for kind in self.document_types if DocumentTypeCatalog.named_in(kind, instructions)
                ],
                "attribute_conditions": [
                    condition
                    for condition in self.attribute_conditions
                    if not ReadConditions.only_for_rows(condition, self.rows, self.document_condition)
                ],
            }
        )

    def allowed_types(self, requested: list[DocumentType]) -> list[DocumentType]:
        """The requested types the profile's own allow, or the profile's when the request names none."""
        if not self.document_types or not requested:
            return requested or self.document_types
        boundary = DocumentMetadataFilter(types=self.document_types)
        return [kind for kind in requested if boundary.allows_type(kind)]

    def text(self, t: LocaleHandler) -> str:
        """The whole condition as the user reads it, the values code compares included, so a misreading shows."""
        documents = DocumentConditionText.of(self.document_condition, None, t, self.metadata_filter)
        return "; ".join(part for part in (documents, self.rows) if part)
