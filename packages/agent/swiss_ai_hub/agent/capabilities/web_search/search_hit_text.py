from collections.abc import Callable
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

ELLIPSIS = " […]"
# A cut is estimated from the text's average size; aiming slightly short of the room settles it in one or two rounds.
CUT_AIM = 0.98
# A longer run without a space is no word but a script written without them, such as Chinese, or a long address.
MAX_WORD_CHARACTERS = 50


class SearchHitText(BaseModel):
    """What the model reads of one hit, and what stays of it when the room is short."""

    model_config = ConfigDict(frozen=True)

    text: Annotated[str, Field(description="All there is to read of the hit.")]
    best_first: Annotated[
        str, Field(description="The text to cut when `text` does not fit, with what matters most at its start.")
    ]
    marker: Annotated[str, Field(description="Says how much of the page `text` is; empty for a whole page.")] = ""
    cut_marker: Annotated[str, Field(description="Says so once the text was cut.")] = ""

    @classmethod
    def sharing(
        cls, texts: list[Self], room: int, size: Annotated[Callable[[str], int], "In the room's unit."]
    ) -> list[Self]:
        """Every hit gets the same room, and what a short one leaves goes to the longer ones. Cutting the hits as one
        text instead would drop the last of them altogether."""
        sizes = [size(hit.text) for hit in texts]
        shares, left = [0] * len(texts), max(room, 0)
        for served, index in enumerate(sorted(range(len(texts)), key=sizes.__getitem__)):
            shares[index] = min(sizes[index], left // (len(texts) - served))
            left -= shares[index]
        return [hit._within(share, size) for hit, share in zip(texts, shares, strict=True)]

    def emptied(self) -> Self:
        """The hit without its text, as short as `sharing` can make it."""
        return self._cut_to("")

    def _within(self, room: int, size: Callable[[str], int]) -> Self:
        if size(self.text) <= room:
            return self
        kept = self.best_first
        while kept and (taken := size(kept + ELLIPSIS)) > room:
            kept = kept[: int(len(kept) * room / taken * CUT_AIM)]
        words = kept.rsplit(maxsplit=1)
        kept = words[0] if len(words) > 1 and len(words[1]) <= MAX_WORD_CHARACTERS else kept.strip()
        return self._cut_to(kept + ELLIPSIS if kept else "")

    def _cut_to(self, text: str) -> Self:
        return self.model_copy(update={"text": text, "best_first": text, "marker": self.cut_marker})
