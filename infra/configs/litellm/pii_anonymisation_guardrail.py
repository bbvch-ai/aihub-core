"""LiteLLM guardrail: anonymise chat requests through the Presidio analyzer, restore the answer while it streams.

Before the call, every text part of every message (system, user, assistant, tool results), the reasoning of earlier
assistant turns and the strings in their tool-call arguments (see ToolCallArguments) go to the analyzer, and the
detected spans are replaced by numbered placeholders (`<PERSON_1>`), one per distinct value, with overlapping spans
merged first so no placeholder is ever broken. The arguments matter because the client sends them back with the values
this guardrail restored, and they stay valid JSON. When anything was masked, a fixed note on the system message tells
the model the placeholders stand for real values: without it, a model now and then asks the user for "the actual name"
or shortens a placeholder it then cannot restore. The model only sees placeholders. On the way back the placeholders are
restored in the answer text, the reasoning text and the tool-call arguments, streamed or not; while streaming only a
possible placeholder prefix (a few characters) is held back, so the answer keeps streaming. LiteLLM's built-in Presidio
guardrail cannot do this: it buffers a streamed answer and numbers overlapping spans separately.

It runs on every call that requests it by name (an agent profile with "Anonymise personal data" on), whatever the
model. With PII_ANONYMISE_EXTERNAL_MODELS=true it also runs on every call to a model whose
`model_info.aihub_hosting_location` is not `local` (a model without the field counts as external); the switch is off by
default, because most deployments serve their models locally. Placeholders already in the input (text a
user anonymised by hand) are passed through, never re-detected and never reused for a new value. The placeholder map
is PII, so it lives only in this process, keyed by the request's litellm_call_id, and is never written into request
metadata, which LiteLLM forwards to spend logs and callbacks. A failed or timed-out analysis fails the call; the
timeout is PRESIDIO_ANALYZER_TIMEOUT_SECONDS.

One analysis costs seconds of analyzer CPU per few thousand characters, and every call of a conversation resends its
whole history. So the texts of one call are analysed side by side, and the spans of a text already analysed are reused
from an in-memory cache keyed by the text's hash: at turn 10 of a chat this cut the analyzer's work per call from 25 s
to under 2 s.

GLiNER also tags pronouns ("Sie", "vous") as PERSON and field labels ("Adresse", "IBAN") as their own type, and in
long documents numbered labels too ("Position 2"). Masking them garbles the prompt and the answer ("Adresse: Adresse")
and hides line numbers from extraction, so a detection is never masked when it is exactly a word from
`pii_allow_list`, in any case, optionally followed by a short number.

Every handled call leaves a `pii-anonymisation` span (pii_anonymisation_audit.py): an admin sees in Langfuse what the
provider received, which the Hub's own traces, written before the gateway, cannot show.

The module is bind-mounted into the upstream LiteLLM image like custom_callbacks.py, so it may only depend on the
stdlib, httpx, LiteLLM and the audit module mounted next to it. The analyzer URL and key come from
PRESIDIO_ANALYZER_API_BASE and PRESIDIO_ANALYZER_API_KEY.
"""

import asyncio
import copy
import hashlib
import json
import logging
import math
import os
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncGenerator, Callable
from typing import Any, Self

import httpx
from pii_anonymisation_audit import AnonymisationAudit

try:
    from litellm.integrations.custom_guardrail import CustomGuardrail
    from litellm.types.guardrails import GuardrailEventHooks
except ImportError:
    # litellm is absent outside its own image (e.g. unit tests import this by path).
    CustomGuardrail = object
    GuardrailEventHooks = None

logger = logging.getLogger(__name__)

TOKEN = re.compile(r"<[A-Z][A-Z_]*_\d+>")
PARTIAL_TOKEN = re.compile(r"<[A-Z_]*\d*\Z")
LOCAL_HOSTING = "local"
EXTERNAL_MODELS_SWITCH = "PII_ANONYMISE_EXTERNAL_MODELS"
CHAT_CALL_TYPES = {"completion", "acompletion"}
JSON_RESPONSE_FORMATS = {"json_object", "json_schema"}
TIMEOUT_SETTING = "PRESIDIO_ANALYZER_TIMEOUT_SECONDS"
# A 20k-token prompt takes about 50 s on the analyzer's 4 CPU threads, longer while other calls queue; past the timeout
# the call fails instead of hanging.
DEFAULT_ANALYZER_TIMEOUT_SECONDS = 150.0
# A conversation's history comes back with every call; spans of a text analysed within this window are reused.
ANALYSIS_CACHE_TTL_SECONDS = 3600
ANALYSIS_CACHE_MAX_TEXTS = 10_000
# Texts of one call analysed at once: enough to overlap a call's messages, few enough that one long conversation does
# not hold every analyzer thread while other calls wait.
PARALLEL_ANALYSES_PER_CALL = 4
# A label may carry a short number ("Position 2", "Art. 5", "Nr. 12a"); four digits at most, so no ID or phone fits.
NUMBERED_LABEL_SUFFIX = r"(?:\s*(?:Nr\.?|No\.?|n°)?\s*\d{1,4}[a-z]?)?"
# Maps of calls that never reached a response hook (client gone mid-stream) are dropped after this.
MAP_TTL_SECONDS = 1800
SYSTEM_ROLES = {"system", "developer"}
# Without it a model now and then takes <PERSON_1> for an unfilled template and asks the user for "the actual name"
# (Kimi-K2.6: 1 call in 20). Fixed text, so a provider's prompt cache keeps matching from one call to the next; its
# examples end in "n", not a digit, so the restorer never mistakes them for placeholders.
PLACEHOLDER_NOTE = (
    "Personal data in this conversation has been replaced by placeholders such as <PERSON_n> or <EMAIL_ADDRESS_n>. "
    "Each one stands for a real value that was provided, and it is restored in your answer. Use the placeholders "
    "exactly as written, in your text and in tool arguments, and do not ask for the values behind them."
)


class AnonymisationUnavailableError(Exception):
    """The analyzer could not be reached or failed, so the call is refused rather than sent unmasked."""


class PlaceholderMasker:
    """Replaces detected spans with <TYPE_N>: one placeholder per distinct value, overlapping spans merged first.

    Numbers are shared across types and skip every placeholder already present in the request, so restoring never
    overwrites a placeholder the user brought in. TYPE is upper-cased: the restorer only recognises upper-case
    placeholders, which keeps ordinary markup such as <br> out of its way.
    """

    def __init__(self, reserved: set[str]) -> None:
        self.tokens: dict[str, str] = {}
        self._reserved = reserved
        self._by_value: dict[tuple[str, str], str] = {}
        self._next = 1

    @staticmethod
    def merge_overlaps(spans: list[dict]) -> list[dict]:
        merged: list[dict] = []
        for span in sorted(spans, key=lambda s: (s["start"], -(s["end"] - s["start"]), s["entity_type"])):
            previous = merged[-1] if merged else None
            if previous and span["start"] < previous["end"]:
                if span["end"] - span["start"] > previous["end"] - previous["start"]:
                    previous["entity_type"] = span["entity_type"]
                previous["end"] = max(previous["end"], span["end"])
            else:
                merged.append(dict(span))
        return merged

    def _new_token(self, entity_type: str) -> str:
        while True:
            token = f"<{entity_type.upper()}_{self._next}>"
            self._next += 1
            if token not in self._reserved:
                return token

    def mask(self, text: str, spans: list[dict]) -> str:
        existing = [(m.start(), m.end()) for m in TOKEN.finditer(text)]
        spans = [s for s in spans if not any(s["start"] < end and start < s["end"] for start, end in existing)]
        parts, cursor = [], 0
        for span in self.merge_overlaps(spans):
            value = text[span["start"]:span["end"]]
            key = (span["entity_type"], value)
            if key not in self._by_value:
                token = self._new_token(span["entity_type"])
                self._by_value[key] = token
                self.tokens[token] = value
            parts += [text[cursor:span["start"]], self._by_value[key]]
            cursor = span["end"]
        return "".join(parts + [text[cursor:]])


class StreamRestorer:
    """Restores placeholders in text that arrives in pieces; a placeholder may be split across pieces."""

    def __init__(self, tokens: dict[str, str]) -> None:
        self.tokens = tokens
        self.max_token_length = max(map(len, tokens), default=0)
        self.hold = ""

    def restore(self, text: str) -> str:
        return TOKEN.sub(lambda match: self.tokens.get(match.group(0), match.group(0)), text)

    def feed(self, piece: str) -> str:
        buffer = self.hold + piece
        cut = buffer.rfind("<")
        if cut != -1 and len(buffer) - cut < self.max_token_length and PARTIAL_TOKEN.match(buffer, cut):
            self.hold, buffer = buffer[cut:], buffer[:cut]
        else:
            self.hold = ""
        return self.restore(buffer)

    def flush(self) -> str:
        rest, self.hold = self.restore(self.hold), ""
        return rest


class AnalysisCache:
    """The analyzer's spans per text, so a conversation's history is analysed once instead of on every call.

    Keyed by the text's SHA-256 and holding only offsets, entity types and scores, so no text is kept; it lives in this
    process's memory only. An entry older than the TTL counts as absent, and the least recently used goes when full.
    """

    def __init__(self, ttl_seconds: float, max_texts: int) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_texts = max_texts
        self._entries: OrderedDict[str, tuple[float, list[dict]]] = OrderedDict()

    @staticmethod
    def key(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def get(self, text: str) -> list[dict] | None:
        key = self.key(text)
        entry = self._entries.get(key)
        if entry is None:
            return None
        stored, spans = entry
        if time.monotonic() - stored > self.ttl_seconds:
            del self._entries[key]
            return None
        self._entries.move_to_end(key)
        return [dict(span) for span in spans]

    def put(self, text: str, spans: list[dict]) -> None:
        key = self.key(text)
        self._entries[key] = (time.monotonic(), [dict(span) for span in spans])
        self._entries.move_to_end(key)
        while len(self._entries) > self.max_texts:
            self._entries.popitem(last=False)


class ToolCallArguments:
    """The strings of tool-call arguments the analyzer reads, and how they are masked.

    A value is analysed as "key: value" and only spans inside the value are kept: alone, a surname such as "Muster" is
    not detected, after "last_name: " it is. A key is masked only when it is data ({"Anna Muster": 92}): property names
    of the request's tool schemas, and keys written like code (`city`, `last_name`, `firstName`) when no schema is sent,
    stay as they are, since the analyzer would mask "last_name" or "city" on their own.
    """

    NOT_JSON = object()
    CODE_KEY = re.compile(r"[a-z_][A-Za-z0-9_]*")

    def __init__(self, schema_keys: set[str]) -> None:
        self.schema_keys = schema_keys

    @classmethod
    def from_request(cls, data: dict) -> Self:
        schemas = [(tool.get("function") or {}).get("parameters") for tool in data.get("tools") or []
                   if isinstance(tool, dict)]
        schemas += [function.get("parameters") for function in data.get("functions") or []
                    if isinstance(function, dict)]
        return cls({name for schema in schemas for name in cls.property_names(schema)})

    @classmethod
    def property_names(cls, schema: Any) -> set[str]:
        if isinstance(schema, list):
            return {name for item in schema for name in cls.property_names(item)}
        if not isinstance(schema, dict):
            return set()
        properties = schema.get("properties")
        names = set(properties) if isinstance(properties, dict) else set()
        return names | {name for item in schema.values() for name in cls.property_names(item)}

    @staticmethod
    def functions_of(message: dict) -> list[dict]:
        calls = [call.get("function") for call in message.get("tool_calls") or [] if isinstance(call, dict)]
        calls.append(message.get("function_call"))
        return [function for function in calls
                if isinstance(function, dict) and isinstance(function.get("arguments"), str | dict | list)]

    @classmethod
    def parsed(cls, arguments: str | dict | list) -> Any:
        """Some clients send an object instead of the JSON string the API defines; both are masked alike."""
        if not isinstance(arguments, str):
            return arguments
        try:
            return json.loads(arguments)
        except ValueError:
            return cls.NOT_JSON

    def is_data_key(self, key: str) -> bool:
        return bool(key) and key not in self.schema_keys and not self.CODE_KEY.fullmatch(key)

    @staticmethod
    def analysis_text(key: str | None, text: str) -> str:
        return f"{key}: {text}" if key else text

    @staticmethod
    def value_spans(key: str | None, spans: list[dict]) -> list[dict]:
        offset = len(key) + 2 if key else 0
        return [span | {"start": max(span["start"] - offset, 0), "end": span["end"] - offset}
                for span in spans if span["end"] > offset]

    def strings_in(self, value: Any, key: str | None = None) -> list[tuple[str | None, str]]:
        if isinstance(value, str):
            return [(key, value)] if value else []
        if isinstance(value, dict):
            return [pair for name, item in value.items()
                    for pair in [*([(None, name)] if self.is_data_key(name) else []), *self.strings_in(item, name)]]
        return [pair for item in value for pair in self.strings_in(item, key)] if isinstance(value, list) else []

    def map_strings(self, value: Any, replace: Callable[[str | None, str], str], key: str | None = None) -> Any:
        if isinstance(value, str):
            return replace(key, value) if value else value
        if isinstance(value, dict):
            return {(replace(None, name) if self.is_data_key(name) else name): self.map_strings(item, replace, name)
                    for name, item in value.items()}
        if isinstance(value, list):
            return [self.map_strings(item, replace, key) for item in value]
        return value

    def texts(self, message: dict) -> list[str]:
        """What the analyzer reads for each argument string; non-JSON arguments count as one text."""
        texts = []
        for function in self.functions_of(message):
            parsed = self.parsed(function["arguments"])
            pairs = [(None, function["arguments"])] if parsed is self.NOT_JSON else self.strings_in(parsed)
            texts += [self.analysis_text(key, text) for key, text in pairs]
        return texts

    def mask(self, message: dict, masker: PlaceholderMasker, spans: dict[str, list[dict]]) -> None:
        def replace(key: str | None, text: str) -> str:
            return masker.mask(text, self.value_spans(key, spans[self.analysis_text(key, text)]))

        for function in self.functions_of(message):
            arguments = function["arguments"]
            parsed = self.parsed(arguments)
            if parsed is self.NOT_JSON:
                function["arguments"] = replace(None, arguments) if arguments else arguments
                continue
            masked = self.map_strings(parsed, replace)
            if masked != parsed and isinstance(arguments, str):
                function["arguments"] = json.dumps(masked, ensure_ascii=False)
            elif masked != parsed:
                function["arguments"] = masked


class PiiAnonymisationGuardrail(CustomGuardrail):
    """Masks chat requests through the Presidio analyzer and restores the answer, streamed or not."""

    def __init__(self, presidio_language: str | None = None, pii_entities_config: dict | None = None,
                 pii_allow_list: list[str] | None = None, **kwargs: Any) -> None:
        self.analyze_url = os.environ.get("PRESIDIO_ANALYZER_API_BASE", "http://presidio-analyzer:3000").rstrip("/")
        self.analyze_url += "/analyze"
        self.api_key = os.environ.get("PRESIDIO_ANALYZER_API_KEY", "")
        # The analyzer registers every recognizer under `de` and covers all languages there; the Hub's per-request
        # language hint (guardrail_config.language) would hit languages it has no recognizers for.
        self.language = presidio_language or "de"
        self.entities = [str(getattr(key, "value", key)) for key in (pii_entities_config or {})]
        self.allow_list = self.allow_list_pattern(pii_allow_list or [])
        self.anonymise_external_models = self.switch(os.environ.get(EXTERNAL_MODELS_SWITCH, ""))
        self.client = httpx.AsyncClient(timeout=self.timeout_seconds(os.environ.get(TIMEOUT_SETTING, "")))
        self.cache = AnalysisCache(ANALYSIS_CACHE_TTL_SECONDS, ANALYSIS_CACHE_MAX_TEXTS)
        self._maps: dict[str, tuple[float, dict[str, str], bool]] = {}
        self._external: dict[str, bool] = {}
        self.audit = AnonymisationAudit()
        super().__init__(**kwargs)

    # ------------------------------------------------------------------ which calls

    @staticmethod
    def switch(value: str) -> bool:
        """Off when unset or false. Any other value counts as on and is logged, never raised: LiteLLM starts without a
        guardrail whose constructor raises, which would also drop the anonymisation profiles request."""
        normalised = value.strip().lower()
        if normalised in ("", "false"):
            return False
        if normalised != "true":
            logger.error("%s must be true or false, got %r: anonymising external models", EXTERNAL_MODELS_SWITCH, value)
        return True

    @staticmethod
    def timeout_seconds(value: str) -> float:
        """The default when unset. Anything but a positive number is logged and falls back to the default, never raised,
        for the same reason as the switch."""
        if not value.strip():
            return DEFAULT_ANALYZER_TIMEOUT_SECONDS
        try:
            seconds = float(value)
        except ValueError:
            seconds = math.nan
        if 0 < seconds < math.inf:
            return seconds
        logger.error("%s must be a positive number of seconds, got %r: using %s", TIMEOUT_SETTING, value,
                     DEFAULT_ANALYZER_TIMEOUT_SECONDS)
        return DEFAULT_ANALYZER_TIMEOUT_SECONDS

    def should_run_guardrail(self, data: Any, event_type: Any) -> bool:
        if not isinstance(data, dict) or "messages" not in data:
            return False
        if super().should_run_guardrail(data, event_type):
            return True
        return self.anonymises_by_location(data.get("model")) and self._event_hook_is_event_type(event_type)

    def anonymises_by_location(self, model: str | None) -> bool:
        return self.anonymise_external_models and self.is_external(model)

    def is_external(self, model: str | None) -> bool:
        """True unless every deployment of the model group says it is hosted inside the deployment."""
        if not model:
            return True
        if model not in self._external:
            from litellm.proxy.proxy_server import llm_router

            deployments = (llm_router.get_model_list(model_name=model) or []) if llm_router else []
            locations = [(d.get("model_info") or {}).get("aihub_hosting_location") for d in deployments]
            self._external[model] = not locations or any(location != LOCAL_HOSTING for location in locations)
        return self._external[model]

    # ------------------------------------------------------------------ request

    @staticmethod
    def allow_list_pattern(words: list[str]) -> str | None:
        """One pattern that must match the whole span. Anchored with string anchors, not ^ and $: the analyzer matches
        with MULTILINE, so ^ and $ would let a span over a line break pass on its first line ("Sie" + "Anna Muster")."""
        words = [word.strip() for word in words if word and word.strip()]
        alternation = "|".join(re.escape(word) for word in words)
        return rf"\A(?:{alternation}){NUMBERED_LABEL_SUFFIX}\Z" if words else None

    async def analyze(self, text: str) -> list[dict]:
        cached = self.cache.get(text)
        if cached is not None:
            return cached
        request = {"text": text, "language": self.language, "entities": self.entities or None}
        if self.allow_list:
            request |= {"allow_list": [self.allow_list], "allow_list_match": "regex"}
        try:
            response = await self.client.post(self.analyze_url, headers={"Authorization": f"Bearer {self.api_key}"},
                                              json=request)
            response.raise_for_status()
            spans = response.json()
        except (httpx.HTTPError, ValueError) as error:
            logger.error("PII analysis failed, refusing the call: %s", error)
            raise AnonymisationUnavailableError(
                f"PII anonymisation is unavailable, so the request was not sent: {type(error).__name__}") from error
        self.cache.put(text, spans)
        return spans

    async def analyze_all(self, texts: list[str]) -> dict[str, list[dict]]:
        """At most PARALLEL_ANALYSES_PER_CALL at once; the first failure cancels the rest, as the call is refused."""
        slots = asyncio.Semaphore(PARALLEL_ANALYSES_PER_CALL)

        async def analyze_in_slot(text: str) -> list[dict]:
            async with slots:
                return await self.analyze(text)

        tasks = [asyncio.ensure_future(analyze_in_slot(text)) for text in texts]
        try:
            return dict(zip(texts, await asyncio.gather(*tasks), strict=True))
        except BaseException:
            for task in tasks:
                task.cancel()
            raise

    @staticmethod
    def texts_of(message: dict, arguments: ToolCallArguments) -> list[str]:
        """The reasoning of an earlier turn counts too: thinking models get it back in tool loops, restored."""
        content = message.get("content")
        texts = []
        if isinstance(content, str):
            texts = [content]
        elif isinstance(content, list):
            texts = [p["text"] for p in content if isinstance(p, dict) and p.get("type") == "text" and p.get("text")]
        if isinstance(message.get("reasoning_content"), str):
            texts.append(message["reasoning_content"])
        return texts + arguments.texts(message)

    @staticmethod
    def mask_message(message: dict, masker: PlaceholderMasker, spans: dict[str, list[dict]],
                     arguments: ToolCallArguments) -> None:
        """Masks in message order, content, reasoning, then arguments, whatever order the analyses finished in, so
        placeholder numbers stay stable from one call of a conversation to the next."""
        content = message.get("content")
        if isinstance(content, str) and content:
            message["content"] = masker.mask(content, spans[content])
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                    part["text"] = masker.mask(part["text"], spans[part["text"]])
        reasoning = message.get("reasoning_content")
        if isinstance(reasoning, str) and reasoning:
            message["reasoning_content"] = masker.mask(reasoning, spans[reasoning])
        arguments.mask(message, masker, spans)

    @staticmethod
    def add_placeholder_note(messages: list[dict]) -> None:
        """Appended to the leading system message, after the client's own instructions, or sent as one when there is
        none (a model whose chat template has no system role would need it elsewhere); it is added after masking, so
        the analyzer never reads it. Never a second system message: some templates accept only one, and only first."""
        first = messages[0] if messages else {}
        content = first.get("content")
        if first.get("role") not in SYSTEM_ROLES:
            messages.insert(0, {"role": "system", "content": PLACEHOLDER_NOTE})
        elif isinstance(content, list):
            content.append({"type": "text", "text": PLACEHOLDER_NOTE})
        else:
            has_text = isinstance(content, str) and content
            first["content"] = f"{content}\n\n{PLACEHOLDER_NOTE}" if has_text else PLACEHOLDER_NOTE

    async def async_pre_call_hook(self, user_api_key_dict: Any, cache: Any, data: dict, call_type: str) -> dict:
        if call_type not in CHAT_CALL_TYPES:
            return data
        started_ns = time.time_ns()
        reason = "model outside the deployment" if self.anonymises_by_location(data.get("model")) else "requested by the call"
        messages = data.get("messages") or []
        arguments = ToolCallArguments.from_request(data)
        texts = list(dict.fromkeys(text for message in messages for text in self.texts_of(message, arguments) if text))
        reserved = {token for text in texts for token in TOKEN.findall(text)}
        masker = PlaceholderMasker(reserved)
        try:
            spans = await self.analyze_all(texts)
        except AnonymisationUnavailableError as refusal:
            self.audit.record(data, {}, reason, started_ns, error=str(refusal))
            raise
        for message in messages:
            self.mask_message(message, masker, spans, arguments)
        if masker.tokens or reserved:
            self.add_placeholder_note(messages)
        self.audit.record(data, masker.tokens, reason, started_ns)
        response_format = data.get("response_format") or {}
        json_output = isinstance(response_format, dict) and response_format.get("type") in JSON_RESPONSE_FORMATS
        self._sweep()
        call_id = data.setdefault("litellm_call_id", str(uuid.uuid4()))
        self._maps[call_id] = (time.monotonic(), masker.tokens, json_output)
        return data

    # ------------------------------------------------------------------ response

    def _sweep(self) -> None:
        now = time.monotonic()
        for call_id in [k for k, (created, _, _) in self._maps.items() if now - created > MAP_TTL_SECONDS]:
            del self._maps[call_id]

    @staticmethod
    def json_escaped(tokens: dict[str, str]) -> dict[str, str]:
        return {token: json.dumps(value, ensure_ascii=False)[1:-1] for token, value in tokens.items()}

    async def async_post_call_success_hook(self, data: dict, user_api_key_dict: Any, response: Any) -> Any:
        if data.get("stream"):
            return response
        entry = self._maps.pop(data.get("litellm_call_id"), None)
        if entry is None:
            return response
        _, tokens, json_output = entry
        text = StreamRestorer(self.json_escaped(tokens) if json_output else tokens)
        args = StreamRestorer(self.json_escaped(tokens))
        for choice in getattr(response, "choices", None) or []:
            message = getattr(choice, "message", None)
            if message is None:
                continue
            for field in ("content", "reasoning_content"):
                if isinstance(getattr(message, field, None), str):
                    setattr(message, field, text.restore(getattr(message, field)))
            for tool_call in getattr(message, "tool_calls", None) or []:
                function = getattr(tool_call, "function", None)
                if function is not None and isinstance(function.arguments, str):
                    function.arguments = args.restore(function.arguments)
        return response

    async def async_post_call_failure_hook(self, request_data: dict, original_exception: Exception,
                                           user_api_key_dict: Any, traceback_str: str | None = None) -> None:
        self._maps.pop(request_data.get("litellm_call_id"), None)

    async def async_post_call_streaming_iterator_hook(self, user_api_key_dict: Any, response: Any,
                                                      request_data: dict) -> AsyncGenerator[Any]:
        entry = self._maps.get(request_data.get("litellm_call_id"))
        if entry is None:
            async for chunk in response:
                yield chunk
            return
        _, tokens, json_output = entry
        text_tokens, args_tokens = (self.json_escaped(tokens) if json_output else tokens), self.json_escaped(tokens)
        restorers: dict[tuple, StreamRestorer] = {}

        def restorer(key: tuple) -> StreamRestorer:
            if key not in restorers:
                restorers[key] = StreamRestorer(args_tokens if key[1] == "tool" else text_tokens)
            return restorers[key]

        last_chunk = None
        try:
            async for chunk in response:
                last_chunk = chunk
                for choice in getattr(chunk, "choices", None) or []:
                    index, delta = getattr(choice, "index", 0) or 0, getattr(choice, "delta", None)
                    if delta is None:
                        continue
                    for field in ("content", "reasoning_content"):
                        if getattr(delta, field, None):
                            setattr(delta, field, restorer((index, field)).feed(getattr(delta, field)))
                    for tool_call in getattr(delta, "tool_calls", None) or []:
                        function = getattr(tool_call, "function", None)
                        if function is not None and function.arguments:
                            key = (index, "tool", getattr(tool_call, "index", 0) or 0)
                            function.arguments = restorer(key).feed(function.arguments)
                    if getattr(choice, "finish_reason", None):
                        self._flush_into(delta, index, restorers)
                yield chunk
            pending = {key: r.flush() for key, r in restorers.items() if r.hold}
            if pending and last_chunk is not None:
                yield self._tail_chunk(last_chunk, pending)
        finally:
            self._maps.pop(request_data.get("litellm_call_id"), None)

    @staticmethod
    def _flush_into(delta: Any, index: int, restorers: dict[tuple, StreamRestorer]) -> None:
        """Release text held back for a finishing choice into the chunk that carries finish_reason."""
        for key, held in restorers.items():
            if key[0] != index or not held.hold:
                continue
            rest = held.flush()
            if key[1] == "tool":
                for tool_call in getattr(delta, "tool_calls", None) or []:
                    if (getattr(tool_call, "index", 0) or 0) == key[2] and tool_call.function is not None:
                        tool_call.function.arguments = (tool_call.function.arguments or "") + rest
                        break
                else:
                    held.hold = rest  # no tool-call delta in this chunk: goes out in the tail chunk
            else:
                setattr(delta, key[1], (getattr(delta, key[1], None) or "") + rest)

    @staticmethod
    def _tail_chunk(last_chunk: Any, pending: dict[tuple, str]) -> Any:
        tail = copy.deepcopy(last_chunk)
        for choice in tail.choices:
            index = getattr(choice, "index", 0) or 0
            choice.delta.content = pending.get((index, "content"), "")
            if hasattr(choice.delta, "reasoning_content"):
                choice.delta.reasoning_content = pending.get((index, "reasoning_content"))
            for tool_call in getattr(choice.delta, "tool_calls", None) or []:
                if tool_call.function is not None:
                    tool_call.function.arguments = pending.get((index, "tool", getattr(tool_call, "index", 0) or 0), "")
        return tail
