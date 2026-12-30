from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import BucketNamespacePair


class DocumentTypeCountsRequest(BaseModel):
    collections: Annotated[
        list[BucketNamespacePair],
        Field(description="The collections whose documents are counted by type.", max_length=100),
    ]
