from typing import Annotated, ClassVar

from pydantic import Field

from swiss_ai_hub.core.events.agent.control_and_display_event import ControlAndDisplayEvent
from swiss_ai_hub.core.generative_ai.knowledge_documents.knowledge_document_selection import (
    KnowledgeDocumentSelection,
)
from swiss_ai_hub.core.generative_ai.retrievers.bucket_namespace_pair import BucketNamespacePair
from swiss_ai_hub.core.i18n.locale_string import LocaleString


class ExtractRecordsEvent(ControlAndDisplayEvent):
    """
    Asks the record-extraction capability for one table across the selected knowledge documents.

    Built with `RecordExtraction.extract(...)`, or by the capability's tool adapter when a model chose
    `extract_records`; answered with `RecordsExtractedEvent`. The collections are the caller's, already narrowed to
    what the asking user may read, never the model's.
    """

    _display_name: ClassVar[LocaleString] = LocaleString.from_i18n_path("lib.events.extract_records_event.name")
    _display_description: ClassVar[LocaleString] = LocaleString.from_i18n_path(
        "lib.events.extract_records_event.description"
    )

    selection: Annotated[
        KnowledgeDocumentSelection | None,
        Field(description="The documents to extract from; none when the request confirms a sample."),
    ] = None
    confirmed: Annotated[
        bool,
        Field(
            description="Whether the user confirmed extracting every document of the selection this conversation "
            "showed a sample of, with its columns, instead of a new selection."
        ),
    ] = False
    fields: Annotated[str, Field(description="What each row holds, in the user's words, e.g. 'date, item, amount'.")]
    record_kind: Annotated[
        str | None,
        Field(description="What one row stands for, e.g. 'invoice' or 'invoice line item'; none when it is left open."),
    ] = None
    instructions: Annotated[
        str | None, Field(description="Which records to keep, e.g. 'only hardware'; never turned into a column.")
    ] = None
    document_condition: Annotated[
        str | None,
        Field(
            description="Which documents count, e.g. 'only contracts with Hooli'; judged on the start of each "
            "document, and a document that clearly fails it yields no rows and is not read further. Never a condition "
            "on single rows, and never the period, which is the selection's `path_date_range`."
        ),
    ] = None
    document_kinds: Annotated[
        list[str],
        Field(
            description="Kinds the documents must be, each narrower than its type, e.g. 'rental agreements'; judged on "
            "the title and start of each document before anything is extracted, and a document of another kind yields "
            "no rows."
        ),
    ] = []
    row_terms: Annotated[
        str | None,
        Field(
            description="Words or a regular expression the lines holding wanted records usually contain; used only "
            "to find the right parts of a long document, never to choose documents."
        ),
    ] = None
    document_terms: Annotated[
        str | None,
        Field(
            description="Words or a regular expression the documents holding wanted records likely contain, such as a "
            "supplier's name; used only to choose which documents are sampled and read first, never to leave one out."
        ),
    ] = None
    collections: Annotated[
        list[BucketNamespacePair], Field(description="The collections the documents are selected from.")
    ]
    notices: Annotated[
        list[str], Field(description="What the caller wants said with the table's summary, e.g. ignored references.")
    ] = []
    cut_short: Annotated[
        bool, Field(description="Whether the caller stopped looking for documents at a limit before it was done.")
    ] = False
    tool_call_id: Annotated[
        str | None,
        Field(
            description="The tool call this answers when a model chose the extraction in a tool loop; none otherwise."
        ),
    ] = None
