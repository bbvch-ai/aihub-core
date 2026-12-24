import json
import re
from collections.abc import Collection, Iterator, Sequence
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field

from swiss_ai_hub.agent.agents.jira_agent.jira_call_refused_error import JiraCallRefusedError
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_reader import JiraJqlReader
from swiss_ai_hub.agent.agents.jira_agent.jira_jql_stretch import JiraJqlStretch

_START = re.compile(r"(?<![\w./-])(?=[^\W\d]|\(|\")")
_WORD = re.compile(r"\w+")
_URL = re.compile(r"https?://[^\s\"'<>)\]]+", re.IGNORECASE)
_QUOTES = "\"'"
_ORDER_FIELD = r"(?:[\w.\[\]]+|\"[^\"]*\")"
_ORDER_BY = re.compile(
    rf"\s+order\s+by\s+{_ORDER_FIELD}(?:\s+(?:asc|desc)\b)?(?:\s*,\s*{_ORDER_FIELD}\s+(?:asc|desc)\b)*", re.IGNORECASE
)
_AFTER_A_JOIN = re.compile(r"(?:\b(?:and|or|not)|&|\||!|[=~<>])[\s(]*$", re.IGNORECASE)
_LONGEST_JOIN = 40
_SENTENCE_END = re.compile(r"[.:;?!…]\s")
_CLOSED_TOO_OFTEN = re.compile(r"[\s)]*\)\s*(?:and|or)\b", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"(?<![\w/-])\[?(?P<name>JQL-\d+)(?![\w-])\]?", re.IGNORECASE)
_WIDENS = re.compile(r"\s*(?:or|not|except)\b", re.IGNORECASE)


class JiraUserJql(BaseModel):
    """The JQL a user typed, kept away from the model: asked to copy a condition, it rewrote it. The model sees
    `[JQL-1]` in its place, code runs the text as typed and puts it back into the answer.

    A text counts as JQL only if a whole stretch of a message reads as conditions and Jira accepts it. Nothing is
    ever shortened to make it fit; what is no JQL stays ordinary text.
    """

    model_config = ConfigDict(frozen=True)

    conditions: Annotated[
        dict[str, str], Field(description="Every condition of the conversation by its name, e.g. JQL-1.")
    ] = {}
    current: Annotated[list[str], Field(description="The names typed in the newest message.")] = []
    sorted_by_user: Annotated[
        list[str], Field(description="Those of the newest message whose ORDER BY was left out.")
    ] = []
    not_accepted: Annotated[
        list[str], Field(description="Texts of the newest message that read as JQL and that Jira refused.")
    ] = []

    @classmethod
    def candidates(cls, messages: Annotated[Sequence[str], "The user's messages, oldest first"]) -> list[str]:
        """What reads as JQL, each text once, for Jira to accept or refuse."""
        return list(dict.fromkeys(stretch.condition for message in messages for stretch in cls._stretches(message)))

    @classmethod
    def of(
        cls,
        messages: Annotated[Sequence[str], "The user's messages, oldest first"],
        refused: Annotated[Collection[str], "The candidates Jira does not accept"],
    ) -> Self:
        accepted = [condition for condition in cls.candidates(messages) if condition not in refused]
        names = {condition: f"JQL-{number}" for number, condition in enumerate(accepted, 1)}
        newest = list(cls._stretches(messages[-1])) if messages else []
        typed = [stretch for stretch in newest if stretch.condition in names]
        return cls(
            conditions={name: condition for condition, name in names.items()},
            current=list(dict.fromkeys(names[stretch.condition] for stretch in typed)),
            sorted_by_user=list(dict.fromkeys(names[stretch.condition] for stretch in typed if stretch.ordered)),
            not_accepted=list(dict.fromkeys(stretch.condition for stretch in newest if stretch not in typed)),
        )

    def hidden_in_message(self, message: Annotated[str, "A message of the user"]) -> str:
        """With what the placeholders stand for below it. Every message explains its own, so a message reads the same
        on every later turn, by which the tool results kept for it are found again."""
        names = {condition: name for name, condition in self.conditions.items()}
        shown, position, used = [], 0, {}
        for stretch in self._stretches(message):
            if stretch.condition in names:
                name = names[stretch.condition]
                used[name] = stretch.condition
                shown += [message[position : stretch.start], f"[{name}]"]
                position = stretch.end
        explained = [
            f"[{name}] stands for this condition the user typed: {condition}\n"
            f'To use it, give typed_jql="{name}"; it then runs exactly as typed.'
            for name, condition in used.items()
        ]
        return "".join([*shown, message[position:], *(["\n\n", "\n".join(explained)] if explained else [])])

    def hidden_in_answer(self, answer: Annotated[str, "An earlier answer, with the conditions put back"]) -> str:
        """The longest condition first, as a short one may be a part of it."""
        for name, condition in sorted(self.conditions.items(), key=lambda item: -len(item[1])):
            for written in dict.fromkeys((condition, self._escaped(condition))):
                answer = re.sub(rf"(?<!\w){re.escape(written)}(?!\w)", f"[{name}]", answer)
        return answer

    def texts_to_put_back(
        self, as_json: Annotated[bool, "Whether the text around them is JSON, so quotes are escaped"] = False
    ) -> dict[str, str]:
        """For a text that is still being streamed. The model also writes the name without its brackets."""
        written = {name: self._escaped(text) if as_json else text for name, text in self.conditions.items()}
        return {f"[{name}]": text for name, text in written.items()} | written

    def put_back(self, text: Annotated[str, "A note, or a whole answer"], as_json: bool = False) -> str:
        """The user never sees a placeholder: every one becomes the condition as it was typed."""
        written = self.texts_to_put_back(as_json)
        return _PLACEHOLDER.sub(lambda found: written.get(found["name"].upper(), found[0]), text)

    def name_for(
        self,
        typed_jql: Annotated[str | None, "The argument of a tool call, e.g. JQL-1"],
        request: Annotated[str, "The words beside it"],
    ) -> str | None:
        """The name of the condition as `conditions` has it, None when the call names none."""
        if not typed_jql or not typed_jql.strip():
            if self.conditions and _PLACEHOLDER.search(request):
                raise JiraCallRefusedError(
                    "Nothing was selected: a condition of the user goes into typed_jql, e.g. typed_jql="
                    f'"{next(iter(self.conditions))}", never into request.'
                )
            return None
        name = re.sub(r"[\[\]\s]", "", typed_jql).upper()
        if name not in self.conditions:
            raise JiraCallRefusedError(f"Nothing was selected: there is no {typed_jql}. {self._what_there_is()}")
        if _PLACEHOLDER.search(request) or _WIDENS.match(request):
            raise JiraCallRefusedError(
                "Nothing was selected: beside typed_jql, request can only narrow the selection, e.g. 'only bugs'. It "
                "cannot add tickets or take the condition away. Two conditions are two calls."
            )
        return name

    def unused(self, used: Annotated[Collection[str], "The names the tool calls gave"]) -> list[str]:
        """Conditions of the newest message that no call used, so the answer is not about them."""
        return [name for name in self.current if name not in used]

    @staticmethod
    def narrowed(*conditions: Annotated[str | None, "Conditions that must all hold; empty ones are left out"]) -> str:
        """Joined by AND; a single one stays character for character."""
        given = [condition for condition in conditions if condition and condition.strip()]
        return given[0] if len(given) == 1 else " AND ".join(f"({condition})" for condition in given)

    def _what_there_is(self) -> str:
        if not self.conditions:
            return "The user's message holds no JQL, so typed_jql stays empty. Describe the tickets in request."
        return f"typed_jql can be: {', '.join(self.conditions)}. One per call; two conditions are two calls."

    @staticmethod
    def _escaped(condition: str) -> str:
        return json.dumps(condition, ensure_ascii=False)[1:-1]

    @classmethod
    def _stretches(cls, message: str) -> Iterator[JiraJqlStretch]:
        """Everything that reads as JQL, from the left, each as long as it goes. Once a condition went wrong, no part
        of it is tried on its own, also not what an AND or OR in the same sentence adds to it."""
        readable = _URL.sub(lambda url: " " * len(url[0]), message)
        position, broken_until = 0, None
        while start := _START.search(readable, position):
            at = start.start()
            before = readable[at - 1] if at else ""
            reader = JiraJqlReader(readable, at, before if before and before in _QUOTES else None)
            if reader.broken:
                broken_until = reader.end
            if not reader.began:
                word = _WORD.match(readable, at)
                position = word.end() if word else at + 1
                continue
            position = max(reader.end, at + 1)
            if not reader.complete:
                continue
            is_part = broken_until is not None and cls._adds_to(readable[broken_until:at])
            if is_part or _CLOSED_TOO_OFTEN.match(readable, reader.end):
                broken_until = reader.end
                continue
            broken_until = None
            order = _ORDER_BY.match(readable, reader.end)
            position = order.end() if order else reader.end
            yield JiraJqlStretch(condition=message[at : reader.end], start=at, end=position, ordered=order is not None)

    @staticmethod
    def _adds_to(between: str) -> bool:
        """Whether what stands between a broken condition and the next one joins them."""
        return bool(_AFTER_A_JOIN.search(between[-_LONGEST_JOIN:])) and not _SENTENCE_END.search(between)
