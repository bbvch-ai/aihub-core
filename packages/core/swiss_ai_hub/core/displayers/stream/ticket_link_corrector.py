import re
from collections.abc import Sequence
from typing import Annotated, ClassVar


class TicketLinkCorrector:
    """Gives a link to a Jira ticket the right site in a streamed answer when the model made the address up.

    Only an address that ends in ``/browse/KEY`` and stands in no text the model saw is changed, so a link to another
    Jira from a ticket's text or a question stays. An address can arrive in pieces, so its start is kept back until
    it is complete; it also ends where the next one begins, as in a list without spaces. Whether the ticket exists is
    not checked.
    """

    _SCHEMES: ClassVar[tuple[str, ...]] = ("https://", "http://")
    _START: ClassVar[re.Pattern[str]] = re.compile(r"https?://")
    _END: ClassVar[re.Pattern[str]] = re.compile(r"[\s\"<>()\[\]{}|\\`^]|[^\x00-\x7f]|(?=https?://)")
    _TICKET: ClassVar[re.Pattern[str]] = re.compile(
        r"(?P<address>.*/browse/(?P<key>[A-Z][A-Z0-9_]*-\d+))(?P<rest>[.,;:!?'*_~]*)"
    )

    def __init__(
        self,
        site: Annotated[str, "Where this Jira's tickets are, with a context path, e.g. https://jira.acme.ch/jira"],
        texts_seen: Annotated[Sequence[str], "Every text the model was given for this answer"],
    ):
        self._site = site
        self._texts_seen = list(texts_seen)
        self._pending = ""

    def feed(self, content: Annotated[str, "The next chunk"]) -> str:
        """What can be shown by now."""
        self._pending += content
        return self._decided(at_the_end=False)

    def finish(self) -> str:
        """The rest, once no more chunks come."""
        return self._decided(at_the_end=True)

    def _decided(self, at_the_end: bool) -> str:
        shown = []
        while start := self._START.search(self._pending):
            end = self._END.search(self._pending, start.end())
            if end is None and not at_the_end:
                break
            stop = end.start() if end else len(self._pending)
            shown += [self._pending[: start.start()], self._corrected(self._pending[start.start() : stop])]
            self._pending = self._pending[stop:]
        kept_from = len(self._pending) if at_the_end else self._start_of_an_address(start)
        shown.append(self._pending[:kept_from])
        self._pending = self._pending[kept_from:]
        return "".join(shown)

    def _start_of_an_address(self, found: re.Match[str] | None) -> int:
        """Where an address begins that is not complete yet, which may be no more than an "h" at the end."""
        if found:
            return found.start()
        length = len(self._pending)
        return next(
            (
                length - size
                for size in range(min(length, len(self._SCHEMES[0]) - 1), 0, -1)
                if any(scheme.startswith(self._pending[-size:]) for scheme in self._SCHEMES)
            ),
            length,
        )

    def _corrected(self, written: str) -> str:
        """Punctuation after the key belongs to the sentence around the address."""
        ticket = self._TICKET.fullmatch(written)
        if ticket is None or self._was_seen(ticket["address"]):
            return written
        return f"{self._site}/browse/{ticket['key']}{ticket['rest']}"

    def _was_seen(self, address: str) -> bool:
        """``…/browse/ENG-1`` does not stand in a text that holds only ``…/browse/ENG-12``."""
        return any(re.search(rf"{re.escape(address)}(?!\d)", text) for text in self._texts_seen)
