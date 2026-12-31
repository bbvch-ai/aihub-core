from typing import Annotated


class StaanUnavailableError(Exception):
    """Staan could not answer a search: unreachable, too slow, the key refused or the credit spent. A caller with
    another search to fall back on names the reason, so a fallback never passes for Staan's own answer."""

    def __init__(self, reason: Annotated[str, "Why Staan did not answer, without the key."]) -> None:
        super().__init__(f"Staan did not answer: {reason}")
        self.reason = reason
