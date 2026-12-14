from typing import Annotated

from pydantic import BaseModel, Field
from swiss_ai_hub.core.generative_ai import ExtractedTableFile


class ExtractedTableEntry(BaseModel):
    """A table extracted in a conversation, as the aggregation tool finds it again on a later turn."""

    extraction_id: Annotated[str, Field(description="The extraction's id, how the model names the table.")]
    file: Annotated[ExtractedTableFile, Field(description="Where every row of the table is stored.")]
    sample: Annotated[bool, Field(description="Whether the table holds only a sample of the selection.")] = False
