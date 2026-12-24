import re
from collections.abc import Mapping
from typing import Annotated


class PlaceholderRestorer:
    """Puts texts back in a streamed answer whose prompt held placeholders in their place, e.g. ``[JQL-1]``.

    A placeholder can arrive in pieces, so an end of the text that may still become one is kept back until the next
    chunk decides it. One that begins or ends with a letter or digit counts only as a word of its own: ``JQL-1`` is
    not part of ``JQL-10``, nor of ``/browse/JQL-1``. Of two that fit, the longer one counts.
    """

    def __init__(self, texts: Annotated[Mapping[str, str], "The text to put back for each placeholder; at least one"]):
        self._texts = dict(texts)
        longest_first = sorted(self._texts, key=len, reverse=True)
        self._pattern = re.compile("|".join(self._as_own_word(placeholder) for placeholder in longest_first))
        self._pending = ""
        self._previous = ""

    def feed(self, content: Annotated[str, "The next chunk"]) -> str:
        """What can be shown by now."""
        self._pending += content
        return self._decided(at_the_end=False)

    def finish(self) -> str:
        """The rest, once no more chunks come."""
        return self._decided(at_the_end=True)

    def _decided(self, at_the_end: bool) -> str:
        shown = []
        while self._pending and (at_the_end or not self._may_continue()):
            found = self._pattern.match(self._previous + self._pending, len(self._previous))
            read = found.group() if found else self._pending[0]
            shown.append(self._texts[read] if found else read)
            self._previous, self._pending = read[-1], self._pending[len(read) :]
        return "".join(shown)

    def _may_continue(self) -> bool:
        """Also true for a whole placeholder: what follows can still make it part of a longer word."""
        return any(placeholder.startswith(self._pending) for placeholder in self._texts)

    @staticmethod
    def _as_own_word(placeholder: str) -> str:
        before = r"(?<![\w/-])" if re.match(r"\w", placeholder) else ""
        after = r"(?!\w)" if re.search(r"\w$", placeholder) else ""
        return f"{before}{re.escape(placeholder)}{after}"
