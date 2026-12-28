from typing import Annotated, Self

from pydantic import BaseModel, Field


class TextWindow(BaseModel):
    """One part of a document too long for one model call.

    It says what it repeats from the window before, because only a record read there can be a copy.
    """

    text: Annotated[str, Field(description="What the model reads, the repeated text included")]
    repeated: Annotated[
        str, Field(description="The start of `text` that also ends the window before; empty when they share none")
    ] = ""

    @classmethod
    def joined(cls, windows: Annotated[list[Self], "Windows that follow each other"]) -> Self:
        """The windows as one, with the text they repeat from each other only once."""
        first, *rest = windows
        parts = [first.text, *(window.text.removeprefix(window.repeated).lstrip("\n") for window in rest)]
        return cls(text="\n".join(parts), repeated=first.repeated)
