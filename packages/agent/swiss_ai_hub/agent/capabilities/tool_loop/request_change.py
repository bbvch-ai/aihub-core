from typing import Annotated

from pydantic import BaseModel, Field


class RequestChange(BaseModel):
    """What the user answered while a tool call was asking them: their words, and the changed request if it changed."""

    text: Annotated[
        str | None,
        Field(
            description="The change in the user's voice and language; it becomes part of their message. None when the "
            "answer changed no request, so only their words are kept."
        ),
    ] = None
    user_words: Annotated[
        str,
        Field(
            description="Only what the user typed. The text may repeat parts a model wrote, which must "
            "not count as the user's own words."
        ),
    ]
