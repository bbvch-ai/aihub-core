from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import (
    BucketNamespacePair,
    DocumentMetadataCounts,
    DocumentMetadataFilter,
    PathDateCounts,
    PathDateRange,
    TypeBoundaryCounts,
)


class ExtractionRun(BaseModel):
    """What every document of one extraction shares, carried on each of its events.

    The join counts results per extraction, so a run that extracts twice, as a model in a tool loop may, assembles
    each table from its own documents only; carrying the count on every event lets it do so from the result alone.
    """

    extraction_id: Annotated[str, Field(description="The `ExtractRecordsEvent` this extraction answers.")]
    file_count: Annotated[int, Field(description="How many documents the extraction waits for.", ge=1)]
    field_names: Annotated[list[str], Field(description="The schema's fields, the table's columns after the source.")]
    criteria: Annotated[str, Field(description="How the documents were selected, for the table's summary.")] = ""
    notices: Annotated[list[str], Field(description="What the summary must say besides the counts.")] = []
    cut_short: Annotated[
        bool, Field(description="Whether discovery or the selection stopped at a limit before extracting.")
    ] = False
    show_collection: Annotated[
        bool, Field(description="Whether the table names each row's collection, as when it spans several.")
    ] = False
    tool_call_id: Annotated[str | None, Field(description="The tool call the extraction answers, if any.")] = None
    document_condition: Annotated[
        str | None,
        Field(description="Which documents count; a document that clearly fails it is skipped after its first part."),
    ] = None
    metadata_filter: Annotated[
        DocumentMetadataFilter | None,
        Field(
            description="The type and attribute filter the documents were selected by; the judge reads it in words "
            "when the run has no document condition."
        ),
    ] = None
    collections: Annotated[
        list[BucketNamespacePair],
        Field(description="The collections the run may read, so a confirmed sample is checked against them."),
    ] = []
    sample: Annotated[
        bool, Field(description="Whether these documents are a sample of a selection too large to extract unasked.")
    ] = False
    total_documents: Annotated[int, Field(description="Documents the whole selection holds.", ge=0)] = 0
    above_ceiling: Annotated[
        bool, Field(description="Whether more documents match than the profile resolves, so the total is a floor.")
    ] = False
    period: Annotated[
        PathDateRange | None,
        Field(
            description="The period the documents are dated in by their paths; judged only where a path leaves it open."
        ),
    ] = None
    path_dates: Annotated[
        PathDateCounts | None,
        Field(description="How the period sorted the selected documents by their paths, for the table's summary."),
    ] = None
    metadata: Annotated[
        DocumentMetadataCounts | None,
        Field(description="How the type and attribute filter sorted the selected documents, for the table's summary."),
    ] = None
    type_boundary: Annotated[
        TypeBoundaryCounts | None,
        Field(
            description="Documents at the request's locations the profile's types left out, for the table's summary."
        ),
    ] = None
