from typing import Annotated

from pydantic import BaseModel, Field


class DocumentTypeCountDTO(BaseModel):
    document_type: Annotated[
        str | None,
        Field(description="The type ingestion classified the documents as; None for documents without one."),
    ]
    count: Annotated[int, Field(description="How many fully ingested documents of the collections have it.")]
