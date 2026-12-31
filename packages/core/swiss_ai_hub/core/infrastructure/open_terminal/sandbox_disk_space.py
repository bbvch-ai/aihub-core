from typing import Annotated

from pydantic import BaseModel, Field

_RESERVED_SHARE = 0.2
_MAX_RESERVED_BYTES = 1_000_000_000


class SandboxDiskSpace(BaseModel):
    """How full the volume with the sandbox homes is, which every user of the platform shares."""

    total: Annotated[int, Field(description="The size of the volume in bytes.")]
    free: Annotated[int, Field(description="The bytes still free on it.")]

    @property
    def room_for_copies(self) -> int:
        """The bytes copies may still take. A full volume keeps every user from saving a file, so some of it stays free
        for them: a share of a small volume, and no more than anyone needs of a large one."""
        return self.free - min(int(self.total * _RESERVED_SHARE), _MAX_RESERVED_BYTES)
