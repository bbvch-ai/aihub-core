from typing import Annotated

from pydantic import BaseModel, Field


class TextWindow(BaseModel):
    """One part of a document too long for one model call.

    It says what it repeats from the window before, because only a record read there can be a copy.
    """

    text: Annotated[str, Field(description="What the model reads, the repeated text included")]
    repeated: Annotated[
        str, Field(description="The start of `text` that also ends the window before; empty when they share none")
    ] = ""
