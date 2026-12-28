from typing import Annotated

from pydantic import BaseModel, Field


class RequestChange(BaseModel):
    """One change the user made to the request while a tool call was asking them."""

    text: Annotated[
        str,
        Field(description="The changed request in the user's voice and language; it becomes part of their message."),
    ]
    user_words: Annotated[
        str,
        Field(
            description="Only what the user typed to change it. The text may repeat parts a model wrote, which must "
            "not count as the user's own words."
        ),
    ]
