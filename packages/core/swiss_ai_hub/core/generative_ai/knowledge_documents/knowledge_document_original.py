from typing import Annotated

from pydantic import BaseModel, Field


class KnowledgeDocumentOriginal(BaseModel):
    """The file a knowledge document was ingested from, as it lies in object storage."""

    bucket: Annotated[str, Field(description="Bucket holding the file.")]
    key: Annotated[str, Field(description="The file's key within the bucket.")]
    size: Annotated[int, Field(description="The file's size in bytes.")]
    version: Annotated[str, Field(description="The stored object's ETag, which changes with its content.")]
