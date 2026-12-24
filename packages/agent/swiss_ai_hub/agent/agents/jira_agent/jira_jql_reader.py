from typing import Annotated

from swiss_ai_hub.agent.agents.jira_agent.jira_jql_token import JiraJqlToken

_COMPARISONS = ("=", "!=", "~", "!~", "<", ">", "<=", ">=")
_HISTORY = {"after", "before", "on", "during", "by", "from", "to"}
_DEEPEST = 30
_SENTENCE_ENDS = (".", ":", "…")
_PUNCTUATION = "\"'`“”„«»‹›‘’‚.,:;!?)]}*…"


class JiraJqlReader:
    """Reads clauses joined by AND, OR, NOT and parentheses from one position of a message on, as far as they go.

    `complete` is False when the end may have cut something short, e.g. in `text ~ memory leak`: such a text is no
    condition, because running a part of it would answer another question. `began` says that it did look like JQL:
    an operator, a list, or EMPTY, WAS and CHANGED in capitals, which are ordinary words otherwise: "the list is
    empty". `broken` says that it got past a field name and then went wrong, so what follows it may belong to it.
    """

    def __init__(
        self,
        text: Annotated[str, "The message"],
        start: Annotated[int, "Where a condition may begin"],
        closing_quote: Annotated[str | None, "The quote right before it, which then ends it"] = None,
    ) -> None:
        self._text = text
        self._start = start
        self._closing_quote = closing_quote
        self._depth = 0
        self._open_value = False
        self.end = start
        self.began = False
        self._past_a_field = False
        read = self._conditions() and not self._goes_on_attached()
        self.complete = read and self.began
        self.broken = self._past_a_field and not read

    def _next(self) -> JiraJqlToken | None:
        """The token at the current position. The end of a sentence is no part of a value, and nothing after it is."""
        if self.end > self._start and self._text.startswith(_SENTENCE_ENDS, self.end):
            return None
        token = JiraJqlToken.at(self._text, self.end)
        if token is None or token.kind != "word":
            return token
        bare = token.text.rstrip("".join(_SENTENCE_ENDS))
        if not bare or bare == token.text:
            return token
        return token.model_copy(update={"text": bare, "end": token.start + len(bare)})

    def _take(self, token: JiraJqlToken) -> bool:
        self.end = token.end
        return True

    def _take_word(self, *keywords: str) -> bool:
        token = self._next()
        return token is not None and token.keyword in keywords and self._take(token)

    def _take_operator(self, *operators: str) -> bool:
        token = self._next()
        return token is not None and token.is_operator(*operators) and self._take(token)

    def _conditions(self) -> bool:
        """An "and" that no condition follows belongs to the sentence: "status = Done and tell me". One that began as
        a condition and went wrong makes the whole text unreadable, and so does an "or": "type = Bug or Story"."""
        if not self._condition():
            return False
        while (token := self._next()) is not None and token.join in ("and", "or"):
            kept_end, kept_began, kept_open = self.end, self.began, self._open_value
            self._take(token)
            self.began = False
            if not self._condition():
                belongs_to_sentence = token.keyword == "and" and not self.began
                self.end, self.began, self._open_value = kept_end, kept_began or self.began, kept_open
                return belongs_to_sentence
            self.began = self.began or kept_began
        return not self._value_goes_on(token)

    def _condition(self) -> bool:
        for _ in range(_DEEPEST):
            token = self._next()
            if token is None or token.join != "not":
                break
            self._take(token)
        if self._take_operator("("):
            return self._group()
        if token is None or token.kind == "operator" or token.join is not None:
            return False
        self._take(token)
        return self._rest_of_condition()

    def _rest_of_condition(self) -> bool:
        if self._take_operator(*_COMPARISONS):
            self.began = self._past_a_field = True
            return self._list_or_value()
        token = self._next()
        if token is None or token.keyword not in ("is", "was", "changed"):
            return self._membership()
        self._take(token)
        self._past_a_field = True
        if token.keyword == "is":
            return self._emptiness()
        self.began = self.began or token.text.isupper()
        if token.keyword == "changed":
            self._open_value = True
            return self._history()
        self._take_word("not")
        self._take_word("in")
        return self._list_or_value() and self._history()

    def _group(self) -> bool:
        self._depth += 1
        read = self._depth <= _DEEPEST and self._conditions() and self._take_operator(")")
        self._depth -= 1
        self._open_value = False
        return read

    def _emptiness(self) -> bool:
        self._take_word("not")
        token = self._next()
        if token is None or token.keyword not in ("empty", "null"):
            return False
        self.began = self.began or token.text.isupper()
        self._open_value = True
        return self._take(token)

    def _membership(self) -> bool:
        """`in` followed by a plain word is ordinary language: "tickets in project = ENG"."""
        self._take_word("not")
        if not self._take_word("in"):
            return False
        if self._opens_list():
            self.began = self._past_a_field = True
            return self._list()
        calls_function = self._value() and not self._open_value
        self.began = self.began or calls_function
        return calls_function

    def _history(self) -> bool:
        while self._take_word(*_HISTORY):
            if not self._list_or_value():
                return False
        return True

    def _list_or_value(self) -> bool:
        return self._list() if self._opens_list() else self._value()

    def _opens_list(self) -> bool:
        token = self._next()
        return token is not None and token.is_operator("(")

    def _list(self) -> bool:
        self._take_operator("(")
        while self._value():
            if self._take_operator(")"):
                self._open_value = False
                return True
            if not self._take_operator(","):
                return False
        return False

    def _value(self) -> bool:
        """A quoted string, a word, or a function: its parenthesis follows without a space."""
        token = self._next()
        if token is None or token.kind == "operator" or token.join is not None:
            return False
        self._take(token)
        self._open_value = token.kind == "word"
        if not self._open_value or not self._text.startswith("(", self.end):
            return True
        self._take_operator("(")
        while (inner := self._next()) is not None and (inner.kind != "operator" or inner.is_operator(",")):
            self._take(inner)
        self._open_value = False
        return self._take_operator(")")

    def _value_goes_on(self, token: JiraJqlToken | None) -> bool:
        """Whether an unquoted last value is followed by another word on the same line."""
        if not self._open_value or token is None or token.kind == "operator":
            return False
        if "\n" in self._text[self.end : token.start] or self._text.startswith(self._closing_quote or "\n", self.end):
            return False
        return not self._orders()

    def _orders(self) -> bool:
        kept = self.end
        orders = self._take_word("order") and self._take_word("by")
        self.end = kept
        return orders

    def _goes_on_attached(self) -> bool:
        """`O'Brien`, `R&D` and `a,b` are one word to the user, although only the first part reads as a value."""
        rest = self._text[self.end :].lstrip(_PUNCTUATION)
        return bool(rest) and not rest[0].isspace()
