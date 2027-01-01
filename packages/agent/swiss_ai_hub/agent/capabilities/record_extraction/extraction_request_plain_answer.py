import logging
import re
from typing import Annotated, Self

from pydantic import BaseModel, Field, field_validator, model_validator
from swiss_ai_hub.core.generative_ai import (
    DocumentAttributeCondition,
    DocumentMetadataFilter,
    DocumentType,
    DocumentTypeCatalog,
    KnowledgeDocumentCriteria,
    KnowledgeDocumentSelection,
    PathDateRange,
)
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.agent.capabilities.knowledge_documents.requested_location import RequestedLocation
from swiss_ai_hub.agent.capabilities.record_extraction.document_condition_text import DocumentConditionText
from swiss_ai_hub.agent.capabilities.record_extraction.read_conditions import ReadConditions

logger = logging.getLogger(__name__)


class ExtractionRequestPlainAnswer(BaseModel):
    """A chat message read as a table request without the search terms: what the reading falls back to when a model
    loops in a term list until its output is cut, since the terms only order the documents and pick the sample."""

    is_table_request: Annotated[
        bool,
        Field(
            description="True when the message asks for records collected from the documents, a question the "
            "documents answer included, or confirms the sample of one; false for anything else, such as a greeting or "
            "a question about the agent."
        ),
    ]
    confirms_sample: Annotated[
        bool,
        Field(
            description="True only when a sample awaits confirmation and the message agrees to extract all of it, "
            "e.g. 'yes', 'go on', 'ja'; false for a new or changed request."
        ),
    ]
    locations: Annotated[
        list[RequestedLocation],
        Field(description="The collections, folders or files the user named; empty when the whole scope is meant."),
    ]
    fields: Annotated[
        str,
        Field(
            description="The table's columns in the user's words: the value of each record, never the result of a "
            "calculation over the records."
        ),
    ]
    record_kind: Annotated[
        str | None,
        Field(
            description="What one row of the table stands for, as a singular noun in the user's words: 'invoice' for "
            "'number, date and amount of all invoices', 'invoice line item' for 'every position of the invoices'. Null "
            "when neither the request nor the columns say."
        ),
    ] = None
    document_condition: Annotated[
        str | None,
        Field(
            description="Which documents count, in the user's words, other than the period that dates them: a "
            "condition the whole document meets or fails, such as its supplier or party, its number, its status or "
            "version, e.g. 'contracts with Hooli', 'only signed versions'. The period goes into period_start and "
            "period_end. Null when every document at the locations counts, or when the rows carry the value "
            "themselves."
        ),
    ] = None
    kind_condition: Annotated[
        str | None,
        Field(
            description="The kind of document the request asks for when it is narrower than a general type, in the "
            "user's words, e.g. 'rental agreements', 'NDAs', 'hotel bills'. Null when the request names only a type, "
            "such as invoices, contracts, agreements or credit notes, or no kind at all."
        ),
    ] = None
    period_start: Annotated[
        str | None,
        Field(
            description="The first day of the period that dates the wanted documents, as YYYY-MM-DD, e.g. "
            "'2018-10-01' for Q4 2018; null when the request names no such period or it has no start."
        ),
    ] = None
    period_end: Annotated[
        str | None,
        Field(
            description="The last day of that period, as YYYY-MM-DD, e.g. '2018-12-31' for Q4 2018; null when the "
            "request names no such period or it has no end."
        ),
    ] = None
    document_types: Annotated[
        list[DocumentType],
        Field(
            description="The types of document the request names, as listed, also one this agent does not read, e.g. "
            "['contract'] for 'contracts with Hooli'; empty when it names none. A document whose type was not recorded "
            "is still read."
        ),
    ] = []
    attribute_conditions: Annotated[
        list[DocumentAttributeCondition],
        Field(
            description="Conditions the request names on a document's recorded values, among the attributes of the "
            "types in scope, e.g. parties containing 'Hooli'; never the period, which goes into period_start and "
            "period_end. Empty when it names none. Each condition stays in document_condition in words as well."
        ),
    ] = []
    instructions: Annotated[
        str | None,
        Field(
            description="Which rows to keep, in the user's words: the kind of row or a condition on a row's values, "
            "e.g. 'only hardware positions', also a supplier, party or date the rows carry themselves, as on a "
            "statement. A condition on the whole document goes into document_condition. Null when every row is "
            "wanted."
        ),
    ]
    calculation: Annotated[
        str | None,
        Field(
            description="The sum, average, count, maximum or comparison the user asked for over the rows, in the "
            "user's words; null when none. The agent lists the values and does not calculate."
        ),
    ]
    document_kind: Annotated[
        str | None,
        Field(
            description="The kind of document the wanted rows stand in, in a few words, e.g. 'supplier invoice with "
            "line items'; no amounts, dates or thresholds. Null when the request does not say."
        ),
    ]
    profile_conflict: Annotated[
        str | None,
        Field(
            description="The other supplier, party, number, status or kind of document the message names than the "
            "profile's instructions allow, that name alone as the message writes it, e.g. 'Initech' when they allow "
            "only Hooli; else null, also for a request for all documents."
        ),
    ] = None
    outside_collections: Annotated[
        list[str],
        Field(
            description="Collections the user asks to read from that the scope does not list, each name as the message "
            "writes it, e.g. 'archive' for 'from the collection archive'; never a type of document or a topic."
        ),
    ] = []

    @field_validator("document_types", mode="before")
    @classmethod
    def known_types_only(cls, names: object) -> object:
        return ReadConditions.known_types(names)

    @field_validator("attribute_conditions", mode="before")
    @classmethod
    def known_attributes_only(cls, conditions: object) -> object:
        return ReadConditions.known_attributes(conditions)

    @field_validator("kind_condition", mode="before")
    @classmethod
    def narrower_kind_only(cls, kind: object) -> object:
        return ReadConditions.narrower_kind(kind)

    @model_validator(mode="after")
    def kind_stated_once(self) -> Self:
        self.document_condition = ReadConditions.beyond_kind(self.document_condition, self.kind_condition)
        return self

    @property
    def path_date_range(self) -> PathDateRange | None:
        """The period as code reads it; a reading that went through `with_readable_period` always has one or none."""
        return PathDateRange.written(self.period_start, self.period_end)

    @property
    def metadata_filter(self) -> DocumentMetadataFilter | None:
        """The named types and the conditions code can compare; None when the request names neither."""
        return DocumentMetadataFilter.of(self.document_types, self.attribute_conditions)

    @property
    def selection(self) -> KnowledgeDocumentSelection:
        """The named places, or the whole scope when the user named none, dated within the period and narrowed by the
        named types and values."""
        criteria = [location.as_criteria() for location in self.locations if location.is_place]
        return KnowledgeDocumentSelection(
            any_of=criteria or [KnowledgeDocumentCriteria()],
            path_date_range=self.path_date_range,
            metadata_filter=self.metadata_filter,
        )

    def with_metadata_the_user_named(self, message: Annotated[str, "What the user wrote, every turn of it"]) -> Self:
        """Only the types the user named and the conditions on whole documents. The reading model adds a type the
        request never names ("any document" read as contracts) and turns a row condition into one on the document
        ("lines from Hooli on the statements" read as parties containing Hooli); either leaves out right documents."""
        types = [name for name in self.document_types if DocumentTypeCatalog.named_in(name, message)]
        conditions = [condition for condition in self.attribute_conditions if not self._only_for_rows(condition)]
        if types == self.document_types and conditions == self.attribute_conditions:
            return self
        logger.info(
            "[knowledge-extraction] types %s and conditions on %s dropped: not named in the request, or only for rows",
            [name for name in self.document_types if name not in types],
            [condition.attribute for condition in self.attribute_conditions if condition not in conditions],
        )
        return self.model_copy(update={"document_types": types, "attribute_conditions": conditions})

    def with_a_conflict_the_user_wrote(self, message: Annotated[str, "What the user wrote, every turn of it"]) -> Self:
        """No conflict unless it stands in the user's words: a model words a request for "all contracts" as one for
        "any party, not only Hooli", and would refuse it. The profile's condition holds either way."""
        wanted, written = (
            " ".join(re.findall(r"\w+", text.casefold())) for text in (self.profile_conflict or "", message)
        )
        if wanted and f" {wanted} " in f" {written} ":
            return self
        return self.model_copy(update={"profile_conflict": None})

    def with_profile_columns(
        self, columns: Annotated[str | None, "The profile's columns; None when it sets none"]
    ) -> Self:
        """The profile's columns first, then the ones the request adds: a profile made for one purpose keeps its
        table's shape whatever a request asks, and a request still gets the extra values it names. A column the
        request repeats is listed once."""
        fixed = self._columns(columns or "")
        if not fixed:
            return self
        known = {column.casefold() for column in fixed}
        added = [column for column in self._columns(self.fields) if column.casefold() not in known]
        return self.model_copy(update={"fields": ", ".join([*fixed, *added])})

    @staticmethod
    def _columns(text: str) -> list[str]:
        return [column.strip() for column in re.split(r"[,;\n]", text) if column.strip()]

    def _only_for_rows(self, condition: DocumentAttributeCondition) -> bool:
        return ReadConditions.only_for_rows(condition, self.instructions, self.document_condition)

    def without_period_folders(self, message: Annotated[str, "What the user wrote, every turn of it"]) -> Self:
        """The locations without the date folders that only repeat the period (`RequestedLocation`), never for a
        Location written in the dialog, which is the user's own. A location that becomes every document makes the whole
        scope the place, so a widened list never reads fewer documents."""
        period = self.path_date_range
        if period is None or not self.locations:
            return self
        widened = [location.without_period_folders(period, message) for location in self.locations]
        if widened == self.locations:
            return self
        unique = {(location.collection, location.path_glob, location.path_regex): location for location in widened}
        locations = [] if any(location.is_everywhere for location in widened) else list(unique.values())
        logger.info(
            "[knowledge-extraction] locations %s widened to %s: their date folders only repeat the period",
            [location.describe() for location in self.locations],
            [location.describe() for location in locations],
        )
        return self.model_copy(update={"locations": locations})

    def with_readable_period(self, t: LocaleHandler) -> Self:
        """The period read once, as ISO days. One no code can read stays in the document condition in the model's
        words, so the form and the judge still see it, and narrows no path."""
        try:
            date_range = self.path_date_range
        except ValueError:
            logger.warning(
                "[knowledge-extraction] unreadable period %r to %r, kept in the document condition",
                self.period_start,
                self.period_end,
            )
            words = DocumentConditionText.period_words(self.period_start, self.period_end, t)
            condition = "; ".join(part for part in (self.document_condition, words) if part) or None
            return self.model_copy(update={"document_condition": condition, "period_start": None, "period_end": None})
        start = date_range.start if date_range else None
        end = date_range.end if date_range else None
        return self.model_copy(
            update={
                "period_start": start.isoformat() if start else None,
                "period_end": end.isoformat() if end else None,
            }
        )
