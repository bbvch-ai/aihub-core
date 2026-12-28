import re
from collections.abc import Callable
from itertools import pairwise

from llama_index.core.node_parser import SentenceSplitter

from swiss_ai_hub.core.generative_ai.structured_extraction.table_lines import TableLines
from swiss_ai_hub.core.generative_ai.structured_extraction.text_window import TextWindow

# Wide enough to hold any single paragraph whole, so a record cut at one boundary is complete in the neighbouring
# window.
WINDOW_OVERLAP_RATIO = 0.1

MIN_WINDOW_TOKENS = 256

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class TextWindows:
    """Splits a document too long for one model call into windows.

    Windows break at line ends first, because a table row is one line without a blank line around it, and the sentence
    fallback would cut it at the decimal point of an amount. Between two table rows they share no text: every row is
    then read exactly once, and nobody has to guess afterwards whether two equal rows are one row read twice. Anywhere
    else a record may span the boundary, so the window repeats the end of the one before, which keeps such a record
    whole in one of them; `RecordMerger` drops the copies.
    """

    @staticmethod
    def split(
        text: str, window_tokens: int, overlap_tokens: int, token_counter: Callable[[str], list[int]]
    ) -> list[TextWindow]:
        if not text.strip():
            return []
        if len(token_counter(text)) <= window_tokens:
            return [TextWindow(text=text)]
        splitter = SentenceSplitter(
            chunk_size=window_tokens - overlap_tokens,
            chunk_overlap=0,
            tokenizer=token_counter,
            paragraph_separator="\n",
        )
        parts = splitter.split_text(text)
        table = TableLines(text)
        windows = [TextWindow(text=parts[0])]
        for previous, part in pairwise(parts):
            between_rows = table.is_row(previous.splitlines()[-1]) and table.is_row(part.splitlines()[0])
            repeated = "" if between_rows else TextWindows._end_of(previous, overlap_tokens, token_counter, table)
            windows.append(TextWindow(text=f"{repeated}\n{part}" if repeated else part, repeated=repeated))
        return windows

    @staticmethod
    def _end_of(text: str, max_tokens: int, token_counter: Callable[[str], list[int]], table: TableLines) -> str:
        """As many whole lines from the end of the text as fit. A parsed PDF often holds a whole paragraph on one line:
        when not even the last line fits, its last sentences, or failing that its last words, but never a piece of a
        table row, which would read as a different record."""
        lines = text.splitlines()
        end = "\n".join(TextWindows._last_that_fit(lines, max_tokens, token_counter)).strip("\n")
        if end or table.is_row(lines[-1]):
            return end
        sentences = TextWindows._last_that_fit(_SENTENCE_END.split(lines[-1]), max_tokens, token_counter)
        return " ".join(sentences or TextWindows._last_that_fit(lines[-1].split(), max_tokens, token_counter))

    @staticmethod
    def _last_that_fit(pieces: list[str], max_tokens: int, token_counter: Callable[[str], list[int]]) -> list[str]:
        start, tokens = len(pieces), 0
        while start > 0:
            tokens += len(token_counter(f"{pieces[start - 1]}\n"))
            if tokens > max_tokens:
                break
            start -= 1
        return pieces[start:]
