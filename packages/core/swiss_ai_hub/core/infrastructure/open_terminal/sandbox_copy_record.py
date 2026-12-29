from typing import Annotated

from pydantic import BaseModel, Field


class SandboxCopyRecord(BaseModel):
    """What a placed copy was made from and looked like right after, to tell an edited copy from an untouched one."""

    source: Annotated[str, Field(description="What the copy was made from; another source never replaces it.")]
    version: Annotated[str, Field(description="The source's version the copy holds.")]
    size: Annotated[int, Field(description="The copy's size in bytes as the sandbox lists it.")]
    modified: Annotated[float, Field(description="The copy's modification time as the sandbox lists it.")]
