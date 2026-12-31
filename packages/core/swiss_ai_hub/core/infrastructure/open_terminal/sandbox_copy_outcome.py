from enum import StrEnum


class SandboxCopyOutcome(StrEnum):
    """What placing a copy did to the sandbox."""

    COPIED = "copied"
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    KEPT = "kept"
    TAKEN = "taken"
    NO_ROOM = "no_room"
