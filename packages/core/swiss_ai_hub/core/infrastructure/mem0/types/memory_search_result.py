from typing import Annotated

from pydantic import BaseModel, Field

from swiss_ai_hub.core.infrastructure.mem0.types.memory import Memory
from swiss_ai_hub.core.infrastructure.mem0.types.memory_relation import MemoryRelation


class MemorySearchResult(BaseModel):
    results: Annotated[list[Memory], Field(description="The list of matching memories.")]
    # mem0 runs without a graph store and omits the `relations` key, so it defaults to empty.
    relations: Annotated[
        list[MemoryRelation], Field(default_factory=list, description="The list of matching memory relations.")
    ]
