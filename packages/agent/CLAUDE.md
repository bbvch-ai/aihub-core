# packages/agent - AI Agent SDK

**Purpose**: SDK for building transparent, workflow-based AI agents. Three parts: the framework (`packages/agent/`),
pre-built agents (`agents/` + `app/`), and playground examples (`playground/`). Business logic for individual steps
(retrieval, LLM calls, memory) lives in agent-specific code or `packages/core`, not in the SDK framework itself.

## Folder Structure

```
packages/agent/                       # SDK framework
├── swiss_ai_hub/agent/
│   ├── agents/                        # Agent base class + production agent implementations
│   │   ├── agent.py                   # Base class (extends DispatchableWorkflow)
│   │   ├── rag_agent/                 # Knowledge QA with retrieval, reranking, memory
│   │   ├── llm_wrapping_agent/        # Simple LLM chat passthrough
│   │   ├── expert_asking_agent/       # Human expert escalation via Teams/Slack
│   │   ├── expert_rag_agent/          # RAG with expert fallback
│   │   ├── few_shot_agent/            # Pattern-matching with examples
│   │   ├── imap_agent/                # Non-conversational IMAP mail read/move + draft-reply
│   │   ├── jira_agent/                # Answers a request from the live tickets of its Jira projects
│   │   ├── knowledge_extraction_agent/ # One table across many knowledge documents (#1888)
│   │   ├── namespace_selection_agent/ # LLM-driven knowledge routing
│   │   ├── retrieval_agent/           # Pure document retrieval (no LLM)
│   │   ├── anonymiser_agent/          # Anonymises text by hand and restores the answer (no LLM)
│   │   └── web_fetch_agent/           # Instructed assistant that always reads the linked pages
│   ├── context/
│   │   ├── run/run_context.py          # Per-run ephemeral state (Redis, 30d TTL)
│   │   └── thread/thread_context.py    # Per-thread persistent state (Redis, 30d TTL)
│   ├── dispatchers/
│   │   └── agent_dispatcher.py         # Core workflow executor (DI, config fetch, step dispatch)
│   ├── i18n/
│   │   ├── agent_locale_string.py      # Multi-locale string resolution for agents
│   │   └── translations/agent/         # Translation files: {name}.{de|en|fr|it}.yml
│   ├── mcp/                            # MCP tool integration (McpClientFactory, McpReactService)
├── rag/                            # Shared RAG step functions and preconditions
│   ├── runners/
│   │   ├── agent_runner.py             # Production runner (NATS, Redis, Milvus, discovery)
│   │   └── agent_test_runner.py        # Test runner (sandboxed, event capture, mock config)
│   ├── steps/                          # Shared step configs (e.g., FewShotStepConfig)
│   ├── tracing/
│   │   └── agent_run_tracer.py         # OpenTelemetry + Langfuse trace integration
│   └── workflow/
│       └── decorators/
│           ├── step.py                 # @step() decorator — defines workflow building blocks
│           └── precondition.py         # @precondition() decorator — step readiness checks

app/                               # Entry points (one per agent, each with main.py + Dockerfile)
├── rag_agent/main.py
├── llm_wrapping_agent/main.py
├── expert_asking_agent/main.py
├── expert_rag_agent/main.py
├── few_shot_agent/main.py
├── jira_agent/main.py
├── namespace_selection_agent/main.py
├── retrieval_agent/main.py
├── knowledge_extraction_agent/main.py
└── web_fetch_agent/main.py

playground/                        # Examples and testing
├── agent/                         # Production-like agents (bot_in_the_loop_agent, hitl_demo_agent,
│                                  #   cron_demo_agent)
├── minimal_workflow/              # 20 self-contained pattern showcases (START HERE)
├── performance/                   # Load testing with performance_testing_agent
└── testing/                       # SDK integration tests
```

## Agent Blueprint vs Agent Profile

The platform separates **what an agent can do** (code) from **how it's configured** (data).

**Agent Blueprint** (`agent_class`): The Python class. Defines workflow steps, event specs, form schema, default config.
One per agent type. Discovered automatically when agents come online. Stored in MongoDB `agent_classes` collection.
Example: `RAGAgent`.

**Agent Profile** (`agent_id`): A user-created configuration of a blueprint. Has a unique URL-safe slug, name,
description, icon, and specific settings. Multiple profiles from one blueprint. Stored in MongoDB `agent_configs`
collection. Example: `rag-agent-hr`, `rag-agent-legal`.

**What you start**: An `AgentRunner` with an agent class (blueprint). It listens on NATS for all profiles of that class.

**What gets a run**: An agent profile. When a `StartEvent` arrives, it carries an `agent_id` linking to a specific
profile. The dispatcher fetches that profile's config via NATS RPC.

**Analogy**: Blueprint = Docker image, Profile = container. Or: Blueprint = class definition, Profile = instance.

**In code**: `AgentConfig.agent_class` is the blueprint name, `AgentConfig.agent_id` is the profile slug.

## Architecture: Decentralized Event-Driven Workflows

This is a custom workflow engine — LlamaIndex is only used for LLMs and retrievers, not for workflow orchestration.

**Inheritance chain**: `DispatchableWorkflow` → `Agent` → concrete agents (e.g., `RAGAgent`)

**Key design property**: Everything is decentralized. Steps are dispatched via NATS/JetStream — consecutive steps on the
same run may execute on different servers. This means:

- No instance state on the agent class
- No in-memory workflow state
- All state lives in Redis (`RunContext`/`ThreadContext`) and JetStream (event history)
- `AgentRunner` cannot track run state — it subscribes to events and delegates to `AgentDispatcher`
- The dispatcher creates a fresh `agent()` instance for each step execution

## The Agent Class

Minimal and stateless. Only class-level attributes — never instantiated by hand.

An agent class holds `@step` methods and class-level attributes only. Anything a step needs beyond that (a refusal, a
validation, building a prompt, filing mail) lives in its own class that the step imports, or in a dependency the
dispatcher injects, never in a method called through `self`. A helper on a blueprint ties reusable logic to that one
blueprint, so another one copies it or subclasses to reach it. Examples: `OversizedInputRefusal`, `AnswerPrompt`,
`AnswerHandBack`, and the email classification agent's `MailTriageValidator`, `MailFiler`, `ReplyDrafting` and
`GroundingDelegation`.

```python
class MyAgent(Agent):
    name: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path("agent.my_agent.metadata.name")
    description: ClassVar[AgentLocaleString] = AgentLocaleString.from_i18n_path("agent.my_agent.metadata.description")
    icon: ClassVar[str] = "mage:robot"

    @step()
    async def start_step(self, event: UserMessageEvent) -> CustomEvent:
        return CustomEvent(data="processed")

    @step()
    async def end_step(self, event: CustomEvent) -> StopEvent:
        return StopEvent()
```

`Agent` (extends `DispatchableWorkflow`) provides introspection: `get_start_events()`, `get_stop_events()`,
`get_hitl_request_events()`, `get_hitl_response_events()` — all cached classmethods that scan `@step()` signatures.

### Capabilities: sub-workflows a blueprint calls with events

What every chat blueprint hands over rather than writing itself lives in **capabilities** under `capabilities/`. A
capability is called the way `HumanInTheLoop` and `AgentInTheLoop` are: a step returns the capability's request event,
built with a typed helper, and a later step picks the result up by declaring the result event as a parameter. Nothing is
installed by listing. Returning a request is what composes the capability's steps into `get_steps()`, and the config is
checked at runner start to carry the capability's form mixin.

```python
class EchoAgentConfig(MemoryFields, ConversationFields, AgentConfig): ...

class EchoAgent(Agent):
    @step()
    async def limit_history_step(self, event: UserMessageEvent, config: ConversationFields) -> Conversation.ContextualizeRequest:
        return Conversation.contextualize(history=limit_chat_history(event.messages, config.input_budget), message=event)

    @step()
    async def recall_memory_step(self, ctx: Conversation.Contextualized) -> Memory.RecallRequest:
        return Memory.recall(ctx.query)

    @step()
    async def assemble_prompt_step(self, ctx: Conversation.Contextualized, memories: Memory.Recalled) -> Conversation.ComposeRequest:
        return Conversation.compose(ctx.history, blocks=memories.blocks)

    @step()
    async def respond_step(self, event: Conversation.Composed, ctx: Conversation.Contextualized, ...) -> list[MemoryStorageRequestedEvent | Conversation.CompleteRequest]:
        answer = ...  # stream with as_stop_step=False
        remember = Memory.remember(query=ctx.query, answer=answer, user=user, topic=topic, agent_config=config, memory=config, locale=t.locale)
        return [*([remember] if remember else []), Conversation.complete(answer=answer)]
```

Reading a blueprint shows every capability it uses, in which order their context reaches the model, and what runs after
the answer. Fan-out is returning a list; waiting is declaring parameters. A disabled capability still answers (an empty
`MemoryRecalledEvent`), so waits never hang. Naming: requests are imperative (`ContextualizeConversationEvent`,
`RecallMemoryEvent`), results are past participles (`ConversationContextualizedEvent`, `MemoryRecalledEvent`), and the
capability class carries both the call helpers (lowercase: `Conversation.compose(...)`) and the event types under their
scoped names (CamelCase: `Conversation.ComposeRequest`, `Conversation.Composed`, `Memory.Recalled`), the way
`AgentInTheLoop.request`/`.response` do. A request's scoped name carries a `Request` suffix
(`Conversation.ComposeRequest`, `Memory.RecallRequest`), so it never differs from its helper only in case, which Sonar
rejects as a blocker (S1845). Annotate steps with the scoped names so a reader sees which sub-workflow an event belongs
to; the composed workflow itself is flat, and the graph, discovery and the event store show the core event names.

**`Conversation`** (needs `ConversationFields` on the config) exposes three calls:

- `contextualize(history, message)` → `ConversationContextualizedEvent`, or a stop event. Runs the **meta-question
  gate** (inspection, the meta answer and its title), derives the query the turn is answered for (the last user message,
  or condensed when `condense_question` is on, then `StandaloneQuestionCondenserEvent` is displayed too), and titles the
  thread. The gate lives here on purpose: a blueprint cannot forget it, so detection can never race the pipeline. Pass
  `message=None` for a programmatic start and inspection is skipped; a blueprint that answers every message as a request
  may omit it for the same reason (the Jira Assistant does: "what changed in 2.0?" read as a question about the
  assistant). The inspection is told the names of the message's attached files: without them, a question about a file's
  content ("what does the User role do here?") reads as one about the assistant, and the meta answer cannot see the
  file.
- `compose(history, blocks)` → `ContextComposedEvent`, the history with the blocks merged behind the leading system
  messages within the input budget, in the order given. Displayed in the chat as what the model saw, so compose the
  prompt the model is actually sent: instructions in the leading system messages of `history`, never added after. When
  it does not fit, the oldest turns give way first, then whole blocks from the front (never part of one); the system
  head and the last turn never do. Consecutive messages of one role leave merged, so send the history unchanged. Images
  in the merged system messages (figures of retrieved documents) move ahead of the last turn's text (`ContextFigures`):
  llama-index sends a system message as text only, and the moved figures follow the user's image rules
  (`ImageAdmission.accepts_images`, `max_images`). `Conversation.fit(history, blocks, config, reserve_tokens=0)` is the
  same composition without the event, for a step that must reason over the context before the prompt is composed (RAG's
  context-sufficiency guard). Both keep the newest turns that fit with `NewestTurns.within(turns, room, counter)`, which
  never lets an assistant or tool turn lead; use it wherever a prompt drops old turns. Anything the step sends next to
  the result must be passed as `reserve_tokens`: the guard reserves its retrieved documents and its own prompt, which
  otherwise overflowed the model's window by their size (issue #2077). The input budget every filled prompt uses,
  `ConversationFields.input_budget`, is `WINDOW_SAFETY_FACTOR` (0.85) of the narrowest model window, held to the admin's
  own `number_of_input_tokens` when one is set (unset is the default; `FALLBACK_INPUT_TOKENS` stands in when no window
  is known). Never read `number_of_input_tokens` directly: use `input_budget`, `input_ceiling` or `held_to_ceiling()`,
  which handle the unset limit. Prompts are counted with tiktoken, which undercounts English by up to 6% against
  Ministral and gemma. Refusing an oversized message (`do_limit_chat_history`) compares against the exact window
  instead.
- `complete(answer, stop=None)` → generates the follow-up questions and ends the run with the given stop event (RAG's
  outcome events) or an `LLMStopEvent` carrying the answer. Return it **last** from the step, behind anything that must
  be published before teardown. The answer (and a given `LLMEvent` stop) is handed back through core's
  `LLMEvent.for_hand_back()`: user and assistant turns only, the newest within `HAND_BACK_BYTES` (200,000), the last one
  cut when it alone is longer. The context the model read stays on `ContextComposedEvent`; carried on here, an attached
  file long in characters (a form of `____` blanks passes the token budget) pushed the completion and the stop event
  past the broker's payload limit and the run never ended.

**Structured answers** (`UserMessageEvent.response_schema`, ADR
`2026_11_02_structured_answers_from_conversational_agents`): a caller may ask for the answer as JSON matching a schema.
The answering call asks for it natively: read
`response_schema = await RequestedResponseSchema.of(run_context, type(self))` and pass it to `display_llm_stream`, which
sends `response_format` to a model with `supports_response_schema`; nothing is added to the prompt. LLM Wrapping and
Few-Shot do; the tool loop only on a turn without tools, since the shape next to the tools made a model answer at once
without reading the attached file. `Conversation.complete` then validates the answer (the supplied stop, if a
non-refusal one was handed over) instead of generating follow-ups, corrects it once with the schema and the error,
thinking off (`StructuredAnswer`) and ends with `LLMStopEvent.structured_output`; a second miss fails the run, and a
refusal ends it at once, without follow-ups. The correction needs the prompt the model read, which the completion no
longer carries (`LLMEvent.for_hand_back`), so every call asking for the shape keeps it:
`await StructuredAnswer.keep_prompt(run_context, answer, response_schema)` right after `display_llm_stream` (the run
context is not bound by the broker's limit). Without a kept prompt the correction falls back to the conversation, with
tool calls whose results are gone taken out. With a schema, the meta-question gate is skipped.
`Agent.supports_response_schema()` is derived: a blueprint that returns `Conversation.complete(...)` and declares only
`LLMStopEvent` completion stops supports it, so RAG does not.

**`HereAndNow`** is no capability but what a model cannot know: `HereAndNow.current()` reads today's date and the
country of the people served from `DeploymentSettings` (`DEPLOYMENT_COUNTRY`, `DEPLOYMENT_TIMEZONE`), and
`.instructions(t)` words both for the system prompt. A blueprint whose model may answer from its own knowledge or search
the web puts it there itself, before the profile's instructions so a profile can overrule it, as
`UniversalAgent.contextualize_step` does. It names the day, never the time, so the prompt stays the same all day and
cacheable.

**`Memory`** (needs `MemoryFields`): `recall(query, org_memory_namespaces)` → `MemoryRecalledEvent` with one block per
scope; `remember(...)` builds the memory-storage delegation directly, no step behind it, so returning it ahead of the
completion is what guarantees it is published before the run tears down (ADR `2026_09_11`).

**`AttachedFiles`** (needs `AttachedFilesFields`: an embedding and a reranking model, preset to `embedding/bge-m3` and
`reranker/bge`, plus the deployment-fixed `share_of_input_budget`, `shortlist_size`, `max_embedded_chars` and
`lexical_pinned`): `read(files, history, query, reserve_tokens)` → `AttachedFiles.Contents` (`AttachedFilesReadEvent`),
empty when nothing readable is attached (images stay image content). Files are read two at a time
(`AttachedFileReader.read_all`), since MinerU serves three conversions at once and a dozen PDFs sent together ran out of
their 503 retries side by side. Each file is split with the ingestion pipeline's `MarkdownStructuralNodeParser`, so
sections keep their headings and tables split between rows, and rendered with `combine_nodes_in_order` as a
`REFERENCE_DOCUMENT`, exactly like retrieved knowledge; notes the model must know (a file cut down, or unreadable; an
unreadable one is also shown to the user as a `NoticeEvent`) follow in a second message. The files share the room left
after `history` and `reserve_tokens`; a file that fits goes in whole, one that does not keeps the sections most relevant
to `query`, and its first sections when there is no query or the ranking fails; a failed embedding still reranks the
sections sharing the query's words. Ranking (`AttachedFileSections.rank`) is hybrid: BM25 over all sections
(`AttachedFileLexicalRanking`, substring counts and a non-negative IDF, no index), a dense ranking over at most
`max_embedded_chars` of not yet embedded text (lexical hits first, then sections spread over the file), reciprocal rank
fusion (`AttachedFileRankFusion`), the top `lexical_pinned` lexical hits kept whatever the fusion says, so an exact
identifier is never ranked out, then core's `rerank_nodes`, back in document order. Embedding requests are bounded per
process (`EMBEDDING_CONCURRENCY`, one semaphore per event loop) and cancelled together when one fails.
`read(..., first_page=, last_page=)` (and the tool's `first_page`/`last_page`) reads those pages of a file that knows
its pages (`ExtractedDocument.is_paged`: MinerU and Document Intelligence mark `PAGE_BREAK`s, and the node parser gives
every chunk its `page`), in order up to the room, with a note naming the pages that fit; a file without page marks is
read as usual and the model is told its pages are unknown. RAG reserves room for its retrieved nodes
(`RAGAgentConfig.retrieved_context_reserve()`), because the files are read in parallel with retrieval and `compose` can
only drop a whole block when they do not fit, and for the sufficiency guard's instructions and query
(`context_sufficient_guard_reserve()`), which the guard sends next to the documents, so its prompt keeps the file block
the answer's does. It emits an `AttachedFileEvent` per file, carrying the text the model received and its citation id,
which chat clients show as a source. Blueprints call it from their `gather_context_step` next to `Memory.recall` and
compose the block after the memories. Chat clients send every file of the current message branch on each turn, so a file
is read again whenever it is asked about; `AttachedFileSectionCache` keeps its sections and embeddings in the
`parse-cache` bucket, so a later read of the same upload needs no download, parse or split, and the same content
uploaded again reuses them (a record per upload, keyed by its agent-scoped S3 location; sections and embeddings keyed by
a hash of the extracted text and re-stamped with the current upload's ids on load; best-effort, expiring with the
bucket). The query used for knowledge retrieval does not consider the files.

**`Knowledge`** (needs `KnowledgeFields`: a reranking model, preset to `reranker/bge`, `retrieve_k` (documents per
database, each with up to the reranker's `top_n` sections) and the deployment-fixed `tokens_per_section`):
`search(references, query, cite_sources)` → `Knowledge.Searched` (`KnowledgeSearchedEvent`), one block with the best
sections of the collections the user referenced (`UserMessageEvent.knowledge_references`, sent by chat clients for `#`
references), empty when none were. Each database is searched with the embedding model it was indexed with (core's
`ReferencedKnowledge`), grouped by document in Milvus so one long document of near-identical pages cannot take every
place, the results reranked together and rendered with `combine_nodes_in_order`. A question that names a file ("read
file test 1") is not matched against file names here: reading a named document is
`KnowledgeDocumentTools.read_knowledge_document`, whose scope includes `#` references. The block is a system message and
its template renders figures as images too: llama-index sends a system message as text only, and `Conversation.fit`
moves those images onto the question (`ContextFigures`). Only collections the injected `AccessChecker` lets the asking
user read are searched; the rest, and collections that no longer exist, are named in the block so the answer does not
read as complete. The user sees the unreadable ones as a `NoticeEvent` (`InaccessibleKnowledge.note_labels`), so the
block tells the model not to list them again. The result is a `ControlAndDisplayEvent` whose `grounding_nodes` chat
clients list as sources. Blueprints call it from `gather_context_step` and compose its block between the memories and
the files, reserving `KnowledgeConfig.context_reserve()` for it in `AttachedFiles.read` when a reference is present. In
RAG it adds to the configured retrieval rather than replacing it.

**`WebFetch`** (needs `WebFetchFields`: `web_fetch: WebFetchConfig | None`, off unless the profile turns it on, with
`max_urls`, `timeout_seconds` and `max_page_characters`): `fetch(urls, cite_sources)` → `WebFetch.Fetched`
(`WebPagesFetchedEvent`), one block with the pages read and a note naming every link that was not and why. While
fetching is off nothing is read, and a message with links gets a note that the assistant cannot open them, since a model
handed a bare URL summarised the page it imagined from it; without links the block is empty. Tool-loop blueprints put
`WebFetch.links_note(message, config, t)` into their instructions instead: the `#` references while fetching is on (they
are not in the message text), the same "cannot open" note while it is off. Pass `WebFetch.links_of(message)`: the links
in the last user message's text, then the `UserMessageEvent.web_references` chat clients send for `#` references, once
each. Links are sorted out by `UrlExtractor.classify` (malformed and non-http(s) links are reported, never fetched), the
first `max_urls` are read and the rest reported as over the limit. Pages load through the platform's Playwright server
(core's `PlaywrightSettings`; agents have no internet access of their own) via `WebPageFetcher`, the one class that
knows the engine. The `playwright` package must have the server image's version (`image_tags.playwright` in
`compose-config.yml`): the server refuses any other client, so a server bump is a package bump. `RequestGuard` performs
every request of the page itself, redirects and subresources included, checked by `UrlSafetyPolicy` on the URL alone
(internal names, non-public IP literals, and any URL Python and the browser could read as different hosts); a catch-all
on the browser context refuses requests from pages the fetched page opens. Where a name leads is never judged in the
agent: agents sit on internal networks only and get no outside DNS (a lookup there failed every link on staging). The
context's proxy, `browser-proxy` (`PlaywrightSettings.PROXY_URL`, Squid), is the Playwright server's only way out and
refuses non-public addresses for the address it connects to; `RequestGuard.reason_for_proxy_refusal` reads its
`X-Squid-Error` (`ERR_ACCESS_DENIED` → blocked host, `ERR_DNS_FAIL` → not found), so its 403 never reads as the site
denying access. `route.fetch` tunnels plain `http://` with `CONNECT` too, and the proxy's error pages are empty, or a
refusal surfaces as `Route.fetch: aborted`. `PageContentConverter` keeps the main content as markdown (Trafilatura).
When that is under a tenth of the page's text, it reads the page whole, without menus, banners and dialogs, a paragraph
per block and its headings as markdown headings: on a news front page article detection keeps one teaser or a login
notice (srf.ch/news kept 188 of 25,000 characters), and the headlines are what tells one story from the next. It walks
the tree without changing it, since lxml refuses to store back control characters a page encodes, such as `&#12;`. A
page is empty below 25 visible characters, counted in characters because Chinese and Japanese leave no spaces between
words. Each page becomes one `IngestedNode` (`FetchedWebPage.to_ingested_node`, id from the URL, `source_origin` the URL
chat clients link), rendered with `combine_nodes_in_order` and cited like retrieved knowledge; the result is a
`SemanticEvent`, so the fetch shows in the trace as a retrieval. Failing to reach the browser raises (a platform fault,
not an unreadable page). `RAGAgent`, `ExpertRAGAgent`, `LLMWrappingAgent` and `WebFetchAgent` call it from
`gather_context_step`, reserving `WebFetchFields.web_fetch_reserve(links)` in `AttachedFiles.read`, and compose its
block after the knowledge and before the files; RAG's sufficiency guard weighs it too, so a page that answers the
question is not rejected for retrieval finding nothing. `UniversalAgent` offers it as a tool with
`web_references=WebFetch.links_of(event)`.

**`WebSearch`** (needs `WebSearchFields`: `web_search: WebSearchConfig | None`, off unless the profile turns it on, with
`max_results`, `read_top_results`, `engines`, `language`, `safe_search`, `time_range` and the page limits):
`search(queries, web, cite_sources)` → `WebSearch.Searched` (`WebSearchedEvent`), the hits as `results` and one block
with the best `read_top_results` read whole through `WebPageFetcher` (so `RequestGuard` and `browser-proxy` apply) and
excerpts of the rest, marked as such. Hits come from `WebSearchHits`: core's `StaanClient` when `STAAN_API_KEY` is set,
else core's `SearxngClient` (one request per query, at most three, taken in turns, each site once). A Staan hit carries
the page Staan read (`WebSearchHit.page`), which is used instead of the browser, cut to the search's per-page share
(`FetchedWebPage.within`); only hits without one are opened through `WebPageFetcher`. A hit not read whole gives the
model Staan's passages, or its snippet when there are none, as for every SearXNG hit. `WebSearchBlock` renders the hits:
for a tool call it fits them to the loop's `max_result_tokens`, else the loop's cut takes the last hits and the citation
rule. The hits share the room equally (`SearchHitText.sharing`), and a page that was cut or does not fit gives its
passages first, then its start. Titles and addresses are bounded (`MAX_TITLE_CHARACTERS`, `MAX_URL_CHARACTERS`), so one
page cannot take the others' room. A publication date Staan knows is shown to the model as `published_at`, never made
up. Staan is sent the market of the profile's `language`, or of the user's locale when it is `auto`
(`StaanMarket.for_language`), since Staan ranks for `fr-fr` when told none; Italian has no Staan market and uses
`en-gb`. A query Staan cannot answer (`StaanUnavailableError`: unreachable, over `STAAN_TIMEOUT` in total, key refused,
credit spent) runs on SearXNG while the other queries keep Staan's answers, the reason joins `unresponsive_engines` as
`staan: …`, and only when Staan answered none of them does `WebSearchedEvent.notice` carry a general sentence in the
user's language (`agent.web_search.notice.fallback`, no provider named) that the OpenWebUI pipe shows as the last
status. It serves the Web Search toggle (`chat_feature = WEB_SEARCH`) only on profiles that turned it on
(`chat_feature_config_field = "web_search"`, published as `Agent.feature_config_fields()` and applied by the
provisioner), and `web_search_step` searches nothing unless `RequestedFeatures.contains(WEB_SEARCH, ...)`. Its steps are
named `web_search_*`, since `Knowledge` already has `search_*`. Hits without a host are dropped by the client, and
`WebSearchedEvent.unresponsive_engines` names the engines that refused, so a blocked search does not pass for an empty
one. The pages and excerpts of one search share `PAGES_CHARACTER_BUDGET` (40,000 characters,
`WebSearchConfig.page_characters`), because the result carries every page twice and events escape non-ASCII text, while
NATS refuses an event over 1 MB. A query no provider answered is in `WebSearchHits.unanswered`, also when SearXNG
answered without hits because its engines refused, and the block names it as failed. The tool's `queries` text names the
deployment's country (the profile's instructions may name another) and asks for no year the user did not mean, because
models otherwise write the country of the question's language and the years their training ended in. `UniversalAgent`
offers it as the `search_web` tool. ADR `2026_11_25_agents_search_the_web_through_searxng`.

**`ToolLoop`** (needs `ToolLoopFields`: iteration and call limits, the per-result token cap, disabled tools and approval
rules; the runner publishes its form with the blueprint's tools as options, so `as_form()` spreads nothing): the model
decides which tools of a tool set to use, until it is done. A blueprint declares sets as class attributes, each named
after its attribute, and calls them where they fit:

```python
class WeatherTools(BaseToolSpec):  # LlamaIndex: every listed method is a tool, schema from signature + docstring
    spec_functions = ["get_weather"]

    def __init__(self, context: ToolContext) -> None:  # built per run: config, user, locale, displayer
        self.context = context

    @ToolOptions.of(label=LocaleString(en="Weather"), approval_summary=LocaleString(en="Weather for {city}"))
    async def get_weather(self, city: Annotated[str, "City, e.g. Zurich"]) -> str:
        """Weather and forecast for a city."""


class WeatherAgent(Agent):
    tools = ToolLoop.over(WebSearch, WeatherTools)

    @step()
    async def loop_step(self, ctx: Conversation.Contextualized) -> ToolLoop.RunRequest:
        return WeatherAgent.tools.run(ctx.history)  # ToolLoopMode.ANSWER; .route(...) is one gathering decision
```

`ToolLoop.Finished` (`ToolLoopFinishedEvent`) carries the reply in `ANSWER` mode (for `Conversation.complete`) and the
tool results as `block` in `GATHER` (for `Conversation.compose` and the blueprint's own answer). Declaring a capability
in a set installs it (the one listing-based installation; validation refuses sets no step runs, and one name meaning two
tools). The profile and the #590 toggles narrow a set per message; the tools they withhold that would serve it are named
in the leading system message (`WithheldTools`), so the model says which tool to turn on instead of denying what the
user refers to (a disabled file reader otherwise answers that no file was attached). Three kinds of tool, the same to
the model:

- **Capability tools**: a capability sets `tool_name` and `tool_options`, overrides `tool_definition(context)` (the
  run's `ToolContext`: config, user, access, locale and the message's `files`, `knowledge_references` and
  `web_references`, which `tools.run(..., files=..., knowledge_references=..., web_references=...)` passes; `None` when
  there is nothing to do) and adds two adapter steps with names of their own, `ToolCallApprovedEvent` → its ordinary
  request with `tool_call_id`, and its ordinary result with a `tool_call_id` → `ToolResultEvent`, so a model-chosen call
  shows the same events as an explicit one. A capability may name a `tool_config` mixin that validation requires
  wherever it sits in a tool set. Four ship: `Knowledge` (`search_knowledge`, `KnowledgeToolFields`: the profile's
  databases and collections via `VectorStoreInput`, or every collection the user can read, plus the message's `#`
  references, all narrowed to what the user may read by `KnowledgeToolScope`), `AttachedFiles` (`read_attached_files`:
  the readable files listed in the description, a call reads the chosen ones fitted to `max_result_tokens`), `Memory`
  (`recall_memory`, offered when the profile reads a scope the run can use) and `WebFetch` (`fetch_web_pages`, offered
  when the profile turned web fetch on and the message links pages, listed in the description within the 1024-character
  limit). It reads only those pages: a call naming any other URL is refused whole, since a URL the model wrote could
  carry the conversation to a site an instruction hidden in a page or file named.
- **Tool families**: a capability with `tool_family = True` owns every tool named `{tool_name}__{member}`, returns its
  members per run from the async `tool_definitions(context)` and each member's options from
  `member_options(name, run_context)`; the profile disables or rules on the family by `tool_name`. **`AgentTools`**
  (`ask_agent`, needs `AgentToolFields`: `agent_tools: AgentToolsConfig | None`) offers one
  `ask_agent__{profile}_{hash}` per online conversational agent the asking user may use, and one
  `ask_agent__{profile}__{event}_{hash}` per other start event an agent announces (not `CronStartEvent`, nor an event
  converting its API input such as inline files), whose parameters are the event's `api_input_schema`; `AgentToolStart`
  checks the model's arguments against it (`ResponseSchemaValidator`), keeps only the inputs it names and rebuilds the
  event by name. The agents come from `CallableAgentsClient` (injected by the dispatcher; the API sends each class's
  start events once, as `CallableStartEvent`s that carry an input schema only when a model can fill the event in),
  filtered by `AccessChecker`, the profile's `only_listed`/`agents` and never the caller, and are kept in the run
  context by `OfferedAgents`, at most `MAX_OFFERED_TOOLS` (40) with the listed agents first. A member's name always
  means one target (`OfferedAgents._tool_name`: 8 hex characters of a hash of class, id and event, behind a readable
  part cut to fit 64 characters), because approvals, declines and rules are stored by tool name and an id is unique only
  per class; a family whose member names depend on what else a run offers would carry them to another target. Labels
  read `{profile name} ({class}/{id})`. None are offered at `AgentToolsConfig.max_depth` (2, fixed). A typed start event
  of an agent the profile does not list defaults to `EVERY_CALL`, and a tool-loop rule on the whole family meets each
  agent's own policy with the stricter applying (`ToolApprovalPolicy.stricter`). A call is an `AgentInTheLoop`
  delegation with the user, its own thread and display, `timeout_seconds` without progress, `max_timeout_seconds` in
  total (`max_wait_minutes`) and the `tool_call_id`; the answer text (a typed stop event's own fields as JSON when it
  has none; a `RefusalStopEvent` with text as `{"reason": …, "answer": …}`, so the calling model can tell "no tickets
  match" from "Jira is down" and act on it; an `LLMStopEvent`'s `notes` follow the text under a "not yet shown to the
  user" line, inside `answer` for a refusal), a fixed failure sentence (the callee's error is logged, never shown to the
  model) or the timeout is the tool result. A run that answered with an extracted table hands it back on its stop event
  (`StopEvent.handed_back_table`, the KEA's `ExtractionAnswer.table`), and `HandedBackTables` takes it as the caller's
  own extraction: only when core's `ExtractionFileStore.owned_by` finds it stored for the asking user and tenant (a
  table of another user leaves the answer text as the result, an expired one returns `result.table_expired`), kept for
  `aggregate_extracted_table` where the caller may call it (`AggregatableTables`), displayed as a
  `RecordsExtractedEvent` under the call's `tool_call_id` (preview and file in the caller's chat) and given to the model
  as `RecordsToolResult`: summary, sums and the first rows, never the whole table. A start event's `Nats-TTL` is dropped
  once for a stream an older SDK created without message TTLs (`JSPublisher`). The delegated run's steps reach the
  caller as `DelegatedProgressEvent`s, and a HITL request in it ends it with an exception. ADR
  `2026_11_27_agents_called_as_tools_through_tool_families`.
- **LlamaIndex tool specs** (`BaseToolSpec` subclasses, built per run with a `ToolContext`) and **LlamaIndex tools**
  (`FunctionTool.from_defaults(...)`), run in `run_function_step`; a raising tool returns an error result instead of
  ending the run. `@ToolOptions.of(...)` on the function sets its label, approval summary, default approval, whether
  every call needs approval, the chat toggle it needs, the argument in which the model says what a call is for
  (`purpose_argument`, shown labelled and never trusted) and the tools a remembered approval of it also lets through
  (`approval_covers`, one-way). `ToolContext.user_text` holds the conversation's user turns and what the user typed into
  a form of this run (`UserText.in_run`), so a tool can tell the user's words from the model's. `ToolContext.topic` is
  the run's `AgentInstanceTopic`; the dispatcher injects a topic only into a parameter annotated exactly
  `AgentInstanceTopic`, never `AgentInstanceTopic | None`.
- **`SandboxTools`** (`capabilities/sandbox/`) is such a spec: open-terminal's own operations (`run_command`,
  `read_file`, `write_file`, `display_file`, …) behind Code Interpreter, run in the user's sandbox home as their
  OpenWebUI account (`OpenWebuiAccountEntity`, recorded by the group sync) in `~/conversations/<thread>/`, which holds
  the conversation's attached files and its extracted tables as CSV. `UserFilesTools.read_my_file` (My Files) reads by
  line through the sandbox, or by page with `first_page`/`last_page`, which extracts the file's bytes with core's
  `DocumentExtractor` (`UserFilePages`) because the sandbox's text has no pages. `display_file` copies the file to
  `agent-files` and emits `SandboxFileDisplayedEvent`, which the pipe registers as an OpenWebUI file on the answer; an
  unchanged file is attached once per run. `SandboxWorkspace.for_user` serves steps that run code without a loop
  (`playground/minimal_workflow/code_execution_workflow`). Every write goes through the sandbox API (issue #2031 mirrors
  the homes one way). `run_command`, `send_process_input`, `write_file` and `replace_file_content` ask once per
  conversation, take an optional `purpose` the sandbox never receives, and cover one-way: `run_command` covers the other
  three, `send_process_input` the two file tools, and each file tool the other; nothing covers `run_command`.

**Knowledge documents and table extraction** (#1888) are two more tool sources, both off unless the profile's
`KnowledgeDocumentFields.knowledge_documents.enabled` is set:

- **`KnowledgeDocumentTools`** (`capabilities/knowledge_documents/`) is a spec over core's `KnowledgeDocumentReader` and
  `KnowledgeContentSearch`: `list_knowledge_documents`, `search_knowledge_content`, `read_knowledge_document`, and
  `rank_knowledge_documents` over core's `KnowledgeSemanticSearch.rank` (#2200), always offered with the others.
  `list_knowledge_documents` also takes `period_start`/`period_end` (#2349): core's `PathDateRange.written` reads them
  (an unreadable one fails the call) and `KnowledgeDocumentListing.dated_within` leaves out the documents whose path
  dates them outside the period, run in `asyncio.to_thread`; the result says how many it left out and how many listed
  have no date in their path. With a period, a glob's date folders that only repeat it are widened first
  (`RequestedLocation.without_period_folders`, an empty `path_regex` counting as none) unless the user wrote them as a
  path (`ToolContext.user_text`), and the result names the glob searched (private#520). It also takes `document_types`
  and `attribute_conditions` (private#572), applied after the period by `NarrowedListing` with core's
  `DocumentMetadataFilter`: each listed document is marked `yes` or `unknown`, the matches first, a filter that leaves
  out every document lists nothing (an extraction sets it aside instead, since a judge follows there), and a condition
  code cannot compare fails the call. Where a document in scope has a recorded type, the first page names the types with
  their counts and attributes (`RecordedTypes`, which the extraction's reading uses too); where none has, a filtered
  listing points at the search and ranking tools instead. The list, search and rank tools take an optional `collection`
  (`database/collection` as their results list it; a path starts inside it, so never in `path_glob`), which narrows the
  collections before anything is listed, searched or ranked, so pages and offsets count that collection only; a name
  outside the scope fails the call with the scope's collections (`KnowledgeDocumentTools._named`).
  `select_knowledge_documents` refuses an `any_of` collection outside the scope the same way, before anything is
  resolved. The scope is `KnowledgeDocumentScope`: the knowledge tool's collections (`KnowledgeDocumentFields` extends
  `KnowledgeToolFields`), narrowed to what the asking user may read and, with `narrow_references`, letting `#`
  references only pick among them (`KnowledgeToolScope.narrowed_collections`); the profile's `path_glob` is applied
  before anything reaches the model, so a model can only narrow it. Results are compact pages with the position first,
  so a cut result never loses where to continue, and errors raise so the loop marks the call failed. A search shows the
  first two matching lines of each document (`SEARCH_PAGE_LIMITS`); when a document has more, the result says so and
  that the shown lines and a part read must never be counted or added up, since a model added up one part of a 74-sheet
  workbook and gave it as the total. A disabled profile gets no functions at all (`spec_functions = []` in `__init__`),
  which is what keeps existing profiles unchanged. `read_knowledge_document` displays each part it reads as core's
  `KnowledgeDocumentReadEvent`, which the OpenWebUI pipe lists as a source under `CitationId.of(document_id)`, the id a
  knowledge search gives the same document; the result tells the model to cite that id (when
  `ToolContext.cite_sources`), never the hex id the tools take, which no chat client links. The ranking stays within the
  same scope and glob; the KEA's discovery prompt and the Universal Agent's `prompt.document_search` (added while the
  document tools are on) say when to search by keyword and when to rank by meaning; the latter also sends counts and
  totals to `extract_records`. `knowledge_documents.discovery` (off by default) belongs to the KEA only:
  `KnowledgeDocumentConfig.as_form()` leaves it out and the KEA adds `discovery_input()`; it replaced the KEA's
  top-level `discovery` and the removed `semantic_search` checkbox, whose stored values are ignored. Tools have no
  per-run store, so each page ranks the whole scope again (one listing, one embedding per model, one grouped search per
  database) under a 20 s `KnowledgeSearchBudget` and slices it; each page says how many documents were ranked, whether
  the ranking was cut, and how many have no passages. A Milvus failure or timeout fails the call with a pointer to the
  keyword tools.
- **`RecordExtraction`** (`capabilities/record_extraction/`, needs `RecordExtractionFields`: the extraction model,
  `max_documents_total`, `max_document_chars`, `max_parallel_extractions`) answers
  `extract(selection, fields, collections, instructions, row_terms, ..., document_terms=, document_condition=)` with
  `RecordsExtractedEvent`: a preview of the table naming every row's file, the whole table as a CSV file, and its
  summary. The selection (`KnowledgeDocumentSelection`, `any_of` criteria) is re-resolved in core's
  `KnowledgeDocumentSelector` within the profile's glob, up to `max_documents_total`; the columns come from
  `RecordSchemaBuilder` on `fields` with the main model. ADR
  `2026_10_26_whole_scope_extraction_and_tables_by_reference`.
  - **Profile types are a boundary** (#573). `KnowledgeDocumentConfig.document_types` (names; set by the Instruction
    section below) becomes `KnowledgeDocumentRunScope.restricting_types` (`KnowledgeDocumentScope.types_of` drops names
    the catalog no longer holds). Code applies it like the glob, before anything reaches a model:
    `scope.allowed(listing)` / `scope.allows(summary)` in `WholeScopeRequest.listing`, the list and read tools, and the
    search and rank tools' matches; core's `KnowledgeDocumentSelector.resolve(..., restricting_types=)` for the planner
    and `select_knowledge_documents`; `ExtractionCallForm.scope` for the form's answer. Core's
    `KnowledgeDocumentListing.of_types` keeps related and unclassified documents and, unlike a request's metadata
    filter, is never set aside. The reading is shown the types outside the boundary (`TypeBoundary.outside_lines`) so it
    can name them, and `TypeBoundary.refusal` answers a reading that names only such types before anything is read (KEA
    discover step, `ExtractionStart`, `ExtractionCallReading`). `UnderstoodRequest` names the profile's types.
  - **The profile's condition is read apart** (aihub-core-private#609). `ProfileInstructionReading` reads the
    instruction prompt into a `ProfileCondition` (document condition, types, values, rows) in a call of its own, next to
    `ExtractionRequestReading` in `WholeScopeRequest.read`: read together, Kimi drops the profile's supplier when the
    message names another. It is kept on `ExtractionRequestAnswer.profile_condition`, outside the schema the model
    fills, and joined by code through `bounded_filter`, `bounded_document_condition` and `bounded_rows`: use these, not
    the request's own fields, wherever documents are selected or judged. `ProfileBoundary.refusal` answers a request
    that contradicts it (`profile_conflict`, kept only when the name stands in the user's words) before anything is
    read; `ProfileBoundary.lines` names it in the answer, the form and the discovery loop. Instructions that cannot be
    read stop the request (`UnreadableProfileInstructionsError`, answered with a message of its own). ADR
    `2026_12_28_profile_condition_read_apart_from_the_request`.
  - **A collection outside the profile is refused.** The reading reports the collections the request names that the
    scope does not list (`outside_collections`); without that field a model left the location empty, which reads every
    document, or took a collection it knew. A folder or file in scope counts as known only while the wording does not
    call it a collection. `CollectionBoundary.checked` keeps the names the user wrote that match nothing in scope and
    refuses those the message being answered clearly calls a collection (`WrittenCollection`: next to a word for a
    collection in the four languages, or as `database/collection`), into `refused_collections`, outside the model's
    schema. A known collection or folder stays beside it only when the wording names it as a place (`is_known_named`,
    `is_folder_named`). A clear name with no known place beside it reads nothing (`CollectionBoundary.refusal`, KEA
    discover step, `ExtractionStart`, `ExtractionCallReading`); anything less clear goes ahead with a line
    (`CollectionBoundary.lines`), so "all contracts" is never refused. `#` references that all lie outside the profile
    are refused before the reading (`reference_refusal`). ADR `2026_12_29_collection_outside_the_profile_is_refused`.
  - **Profile columns lead every table** (#573 follow-up). `RecordExtractionConfig.columns` (set by the Instruction
    section below; `profile_columns` trims it) is passed to the reading (`profile_columns` in `read_request`, so the
    model lists only further columns) and merged in code by `ExtractionRequestPlainAnswer.with_profile_columns`: in
    `WholeScopeRequest.read` (agent and `extract_records`) and again after a form answer (`confirm_request_step`,
    `ExtractionCallReading.answered`). Profile columns come first, a request only adds;
    `UnderstoodRequest.text(..., profile_columns)` names them on their own line.
  - **One row is what the request asks for.** The reading fills `record_kind` ("invoice", "invoice line item"; null when
    open), because `fields` alone ("number, date and amount") does not say it. It travels on `ExtractRecordsEvent` and
    on `RecordSchema`, words both the schema and the extraction prompt, and `UnderstoodRequest` shows it as *One row
    per*. ADR `2026_12_29_one_row_is_what_the_request_asks_for`.
  - **Instruction section reads one type** (#573 step 7). `ProfileInstructionConfig` (KEA folder; field `instruction`,
    on by default) holds the prompt, one `document_type` (core `DocumentTypeSelect`, required; the Admin UI lists only
    the types `POST /knowledge/document-types` counts in the form's collections) and `columns`. The KEA validator
    `apply_the_instruction_section` maps a picked type onto `knowledge_documents.document_types` + `strict_types=True`
    and `record_extraction.columns` (empty: the type's default set); without a picked type the stored legacy types and
    columns stay. The section's prompt is the only profile instructions
    (`KnowledgeExtractionAgentConfig.instructions_in(locale)`; section off: none); the old `instructions` field is gone
    and a stored value is never read. `strict_types` flows through `KnowledgeDocumentRunScope`,
    `KnowledgeDocumentSelector.resolve(strict_types=)`, `ExtractionCallForm` and `TypeBoundary` into core's
    `DocumentMetadataFilter.strict` (no related or untyped document). `WholeScopeRequest._profile_kind` sets
    `document_kind` from the type's description. What the type leaves out is not counted in the answer; unclassified
    documents wait for the classification backfill. The request reading sees the profile prompt for its guidance only
    (`read_request` prompt, `profile_instructions`); its condition is read apart, see above. ADR
    `2026_12_18_profile_instruction_section_reads_one_type`.
  - **Asking is a profile switch** (#573). `RecordExtractionConfig.confirm_request` (off by default) turns on the
    request forms and the sample below; `ExtractionConfirmation.asks(config, run_context)` is false without it and
    always in a run called as a tool (`ToolApprovals.nobody_to_ask`), since the dispatcher fails such a run when it
    asks. A run that does not ask resolves the selection uncapped (`sys.maxsize`) and reads every document up to
    `max_documents_total`; above it `ExtractionPlanner._above_ceiling` answers with the exact count, the reading, the
    path-date and metadata counts and the facets over all matches, and builds no schema. The KEA then starts the
    extraction (or its discovery loop, after the request as read) through `ExtractionStart` without a form, and
    `complete_step` puts `UnderstoodRequest.text` (the reading kept in the run, the run's collections, and with
    discovery that documents may be missing) above the table and into the follow-ups' summary.
  - **One answer extracts the whole selection.** There are no parts and no *continue*. Where the run asks, a selection
    of more than `SAMPLE_ABOVE_DOCUMENTS` (100, fixed) first extracts a sample of five documents picked by
    `ExtractionSample` (ranked by meaning on `document_terms` + `document_condition` + `instructions` + `fields` unless
    `knowledge_documents.discovery` is on, whose model already ranked; a ranking that fails, times out or places none
    falls back to documents matching `document_terms` and `row_terms` in one id-only scan each; then
    `SelectionFacets.sample`), with the columns, the row condition, the estimate (`ExtractionEstimate`) and facets; the
    same order puts the likeliest first when a selection above 100 is extracted whole (`ExtractionPlanner._whole`). The
    selection and its schema wait per thread in `SampleAwaitingConfirmation`, and `confirm_sample(...)` (the Knowledge
    Extraction Agent's request reading, the Universal Agent's `extract_records(confirm_sample=true)`) re-resolves and
    extracts it whole with the sample's columns. An answer that showed a sample cannot confirm it (`_ANSWER_USED_KEY` in
    the run context). Above the ceiling only narrowing is offered and the facets carry no counts.
  - **Every document in its own step**, in parallel. `ExtractionSlots` bounds per replica both the model calls (`calls`,
    passed to core's `RecordExtractor` as its window limiter) and the documents held at once (`documents`), as separate
    semaphores. A document longer than `max_document_chars` is read in at most 12 windows chosen by `row_terms` (ADR
    `2026_10_21_partial_reads_of_long_documents_in_record_extraction`); its rows read "file (partly read)". With row
    instructions, rows the model marks `unsure` are kept and shown in a Match column. Progress thoughts name a long
    document when it starts, each document when it finishes with its first rows, and, through `ReadingHeartbeat`, a
    document still read after a minute.
  - **Document condition** (#2347, ADR `2026_11_18_document_condition_judged_in_the_first_extraction_window`).
    `ExtractRecordsEvent.document_condition` rides on every document's `ExtractionRun` to core's `RecordExtractor`,
    which judges it on window 0 first and alone. A "no" skips the document: `DocumentExtractedEvent.skipped_reason` (one
    line, at most 200 characters, `progress.skipped_unknown` when empty), no rows stored, a `progress.skipped` thought,
    and `RecordsExtractedEvent.skipped_count`; a skip is never a failure. An "unsure" document is read whole, every row
    is marked `record_match="unsure"` (`document_unsure`), so the Match column shows. The summary reads counts → sums →
    preview → empty columns → criteria → document condition with its period → period by path → left-out paths → skipped
    block → no rows → unsure documents → unsure rows → contradictory discounts → unread amounts → partly read → failed
    block → notices; `capped()` cuts from the end, and the list budgets (`SKIPPED_LIST_BYTES`, `FAILED_LIST_BYTES`,
    `MISREAD_LIST_BYTES`, `LISTED_BYTES`, `PATH_DATE_LIST_BYTES`) keep the worst case without notices well under
    `SUMMARY_BYTES`. Failure and skip reasons pass through `DocumentRecordExtraction._one_line`, so model output cannot
    break the summary's list. The Universal Agent's `extract_records` gets its document condition from the request's
    words, through the same reading step.
  - **Period by path** (#2349, ADR `2026_11_21_document_periods_matched_against_path_dates_by_code`). The selection's
    `path_date_range` is applied by core's `KnowledgeDocumentSelector` and never written into `document_condition`.
    `ExtractionRun` carries it as `period` with the selector's `PathDateCounts` as `path_dates`. `ExtractionPlanner`
    sets `DocumentExtractionRequestedEvent.dated_by_path` when the path dates a document wholly within the period; such
    a document is judged on the user's condition only, every other one on the condition plus the period put into words
    by `DocumentConditionText` (`agent.record_extraction.period.*`, ISO days). The same text is what the summary, the
    sample's interpretation and the semantic ranking read; the user's condition is cut before the period is appended.
    When the period leaves nothing, the answer gives the counts, up to ten left-out paths and their years. Without a
    period the run, the judge input and the summary are unchanged.
  - **Type and attributes** (#2348, ADR `2026_11_26_documents_selected_by_ingested_type_and_attributes`). The KEA's
    reading adds `document_types` and `attribute_conditions`, written against the types in scope and their attributes
    (`SelectionFacets.document_types`, from the catalog); `ExtractionRequestPlainAnswer.metadata_filter` keeps the
    readable ones (a type or attribute name outside the catalog is dropped, never the reading) and `selection` carries
    it. `WholeScopeRequest.read` applies `with_metadata_the_user_named`: a type the user's turns never name is dropped,
    and so is a condition whose value the row condition (`instructions`) states but `document_condition` does not
    ("lines from Hooli on the statements"). `ExtractionRun.metadata_filter` carries it to the judge: when the reading
    wrote no `document_condition`, the judge reads the filter in words (`DocumentConditionText.for_judge`), so unknown
    documents are never read unjudged. The form shows it under Document Condition (`DocumentConditionText.metadata`),
    dropping that part drops it, and `SelectedExtraction.of` sets the confirmed filter on a discovered selection. The
    selector's `DocumentMetadataCounts` ride on `ExtractionRun.metadata` into the summary (`summary.metadata`,
    `summary.metadata_excluded`), the sample's notices and the "nothing selected" answer; `_criteria` names the filter.
    Without a named type or value the run is unchanged.
  - **Rows and tables by reference** (#2220). A document's rows go to core's `ExtractionFileStore` (`agent-files`
    bucket) and its `DocumentExtractedEvent` carries `rows_key`, `row_count` and `unsure_count`; `ExtractionTable` loads
    them, writes the CSV (`ExtractedTableCsv`) and puts a preview of at most 100 rows (cells cut there only) and the
    `ExtractedTableFile` on the event. The preview cuts cells at `CELL_CHARACTERS` (100) and leaves out columns empty in
    every row, which the summary names: chat clients squeeze a wide table into the answer's width, so a long cell or a
    row of empty columns stretched every row many lines deep. A field named like a column the table adds itself (File,
    Match) or like another field gets a number (`File 2`), so figures and notes over the table never read the wrong
    column; the aggregation then refuses the field's own name (`file`), which could mean either. The CSV keeps every
    column and value whole, and is named `ExtractionTable.filename` (the one filtered type and the period, e.g.
    `invoice_2026-10-10_to_2026-10-20.csv`). `ExtractionRowOrder` sorts the rows by the first field with a value, never
    by the source columns, before both the preview and the CSV are written, so the two agree. No event grows with the
    rows, pinned by `test_event_sizes.py`.
  - The join is per extraction: every per-document event carries its `ExtractionRun` (id, file count), and
    `assemble_table_step` is triggered by each result and fires once its extraction has a result per document. A failing
    document answers with its failure rather than raising, since the join waits for one result per document.
  - As a tool, `extract_records` (default approval `NEVER`; the shipped templates still set it explicitly) takes the
    whole request in words (`ExtractRecordsRequest`: `request`, or `confirm_sample`), never structured criteria that
    could disagree with it (#573). `ExtractionCallReading` reads it with `WholeScopeRequest.read`, the KEA's own reading
    step (moved into this capability with `ExtractionRequestReading`, its answers, `ExtractionRequestParts` and
    `UnderstoodRequest`; the KEA keeps only `ChatRequest`, its form's events and notices, its sample confirmation and
    profile instructions), as a one-message conversation without profile instructions, so the call gets the period,
    types, attributes and document condition from its words and reads every document in scope at the places it names.
    The request is the calling model's words, so whether a date folder that repeats the period stays is judged on the
    user's own words (`UserText.in_run`: the user turns of `RunToolLoopEvent.history` and what the user typed into a
    form of this run, never the parts it showed as understood; `user_text` of `WholeScopeRequest.read`; the KEA passes
    none, its history holds the user's own words). An unreadable request, one without columns, or places that hold
    nothing go back to the model as the result. Unless the run asks, `ExtractionCallReading.extraction` extracts it as
    read with `UnderstoodRequest.text` as the first notice of the summary. Where it asks, `ExtractionCallForm` (the
    call, its scope, the `reading` and the user's words, kept in the run) returns an `ExtractionCallFormRequestEvent` (a
    core `HumanInTheLoopQuestionsRequestEvent`) with the KEA's four parts from `ExtractionRequestParts`: Location (the
    scope's collections, when several, and largest folders as the hint, `ExtractionForm.places`), Document Condition
    with the period in words, Filter Condition and Values to extract; no keywords, which only order the documents.
    `answer_extraction_form_step` applies the answer with the KEA's `ExtractionRequestAnswers`
    (`ExtractionCallReading.answered`): an option or a typed yes needs no model; anything written is read once more
    after the form and extracted without a second one. That second reading loses the date folders that repeat its own
    period or the one understood before the form, when the dialog kept the Location and for every typed reply, since the
    conversation before the form is the model's request; a Location written into the dialog is read as written. A no
    returns `form.declined` as the tool result, a reply that is no table request `form.rewritten`, and a new call is
    asked again. When the user corrected or dropped a part, the changed table (`UnderstoodRequest.changed`: the call's
    request as its name, what the user typed, the parts as understood, and that the rest of the message stays) is noted
    with `RequestChanges` and the loop adds it to the user's own message, since a model told only in the result
    (`CHANGED_IN_FORM`, still there for later turns) went on with the message as first written. `confirm_sample=true`
    skips the form. Then the same steps run; the user sees the preview from the result event itself (the pipe pins it as
    a block and attaches the CSV, the API's `ChatService` turns it into answer text with a download link) and the model
    reads the summary and the first rows. The event's `sums` give the sum of every column holding only numbers over all
    rows (`ExtractionColumnSums`). `RecordsToolResult` gives them only to a model with neither
    `aggregate_extracted_table` nor the code sandbox, for questions about every row: one that can compute quoted the sum
    over all contracts, expired ones included, as the total of the current ones. A model that can compute is told that
    no total has been computed yet, and `aggregate_extracted_table` says when its figures cover the whole table because
    no conditions were given. Where the rows hold several currencies or units it is told so, by the event's
    `unit_columns`: the first rows can all be in CHF, and a model then added the EUR rows to them. Where the table holds
    an amount before and after discount (`DiscountedAmounts`, found by the column headers), `ExtractionTable` empties
    the amount before that its own discount contradicts and names the row in the summary, and the model is told to
    compare figures from elsewhere with both columns: a usage overview was compared with the amount after discount. No
    figure comes from the first rows: those are all the model sees of the table. The sums are the model's alone, never
    part of the summary a person reads, since a sum of a year or an id column reads as a figure there. Where the rows
    hold several currencies or units (`TableUnitColumns`, by column name or values), the sums and every figure of
    `aggregate_extracted_table` are given per currency or unit, never added up, each amount by its own unit column (net,
    VAT and gross with a currency each come in a table each), a price also by the currency when its own column holds
    units, and one whose name states its currency ("Betrag CHF") by none; the spellings of one (CHF, Fr., Franken; Stk.,
    Stück) count as one (`TableUnitColumns.canonical`), in groups and `equals` conditions on such a column too, never on
    other text (the canton FR is no CHF). A sample has no sums. `ExtractedTableTools` (`aggregate_extracted_table`,
    offered with the knowledge documents or the agent tools, `ExtractedTableTools.offered_for`) computes counts, sums,
    minimums, maximums and averages over the stored CSV, filtered by conditions and per group, in code
    (`TableAggregation`), so a follow-up question needs no new extraction and no figure comes from the model. Grouped by
    two or three columns, the result also gives the figures and the number of different values per single column, before
    the groups: given only the groups, a model added up the totals per notice period itself and got them wrong. What the
    answer must pass on (a sample, documents read only in part, several currencies) stands before the tables, as the
    loop cuts a long result at its end. The user sees documents read only in part as a notice as well
    (`PartlyReadDocuments`), whatever the model writes. `AggregationLists` lists every group while the result fits
    `TableReadingBudget.page_tokens`, which follows the profile's `max_result_tokens`, never a fixed number: a model
    added up the 50 groups listed as if they were all. Where they do not fit, the totals per single column get their
    room first and the groups a quarter of the whole at most (`SHARE_OF_A_CUT_LIST`), announced before the list: a model
    took a list that missed only a few groups for complete. Lines for all rows cannot be left out as groups can, so more
    than `MAX_TOTALS_REPEATED` are written once, under the groups. Groups without such totals are listed up to
    `GROUPS_WITHOUT_TOTALS` where they fit, and a column with almost a value per group gives way to them. The tables it
    reads are the ones `extract_tool_result_step` kept in the thread (`ExtractedTables`, per profile, the newest five,
    added in one step with core's `BaseContext.update`, since several extractions of one turn finish side by side), and
    only where the run may call the tool (`ToolAvailability`: declared, not disabled, toggle on), whose id the result
    then names. A kept table is marked a sample whenever it is one (`RecordsExtractedEvent.sample`), above the profile's
    ceiling too, where no one can confirm it. Each kept table records the locale it was written in, so its Match and
    File columns are found on a later turn in another language. A model's pattern is compiled once, at most 500
    characters, and matched on the `regex` engine within one `PATTERN_SECONDS` budget per call, in a worker thread.
    `ToolLoop.run_function_step` passes the run context to spec tools for it. ADR
    `2026_12_14_figures_over_extracted_tables_computed_by_code`. `read_extracted_table_rows`, in the same spec, hands
    the model the rows of a kept table as numbered CSV pages (`TablePage`; only the columns and rows it asks for, row
    numbers as in the stored table) for questions about what the rows say, and every page names the rows it covers and
    where the next one starts, plus the starts of up to five following pages that fit the answer's budget, to be read
    side by side in one round. An aggregation result names the conditions it counted (values cut), so counts made one
    call per condition keep their labels. `above`, `at_least`, `below` and `at_most` compare numbers, or dates by day
    when the value is a date (`TableDate`). A value that reads as both (`2025`, `3.2025`) is what most of its column's
    cells are (`TableDate.is_meant`), so one stray number hides no date and a rate is never a month. Both table tools
    name the rows left out only because their cell holds no certain date (`TableAggregation.filtered`). A page stays
    under `PAGE_SHARE_OF_RESULT` of the loop's `max_result_tokens`, and one answer reads at most `TURN_SHARE_OF_INPUT`
    of `ConversationFields.input_budget` (`TableReadingBudget`, counted in the run context in one step, since pages of
    one round are read side by side); past it the tool names the rows left, because more rows would make the loop
    condense earlier pages and the answer would no longer know what it covered. `AggregatableTables.keep` returns the
    tools the run may call on the table, each disabled on its own: the two table tools and the sandbox's `run_command`
    (Code Interpreter on), and `RecordsToolResult` points the model at exactly those. `SandboxWorkspace.prepare` places
    every kept table of the conversation in its sandbox folder as the stored CSV, beside the attached files, once each
    (recorded as `extracted-table:{id}` in `ConversationAttachments`' record); a table that expired is left out. A table
    the run wanted and found gone (expired) goes into `LostTables` in the run context, as does one whose sandbox file
    alone was missing, worded apart and with the table tools the profile leaves on (`ExtractedTableTools.enabled_for`),
    and every later table, extraction and `run_command` result repeats that the answer must say so: told only by the
    failing call, models extracted again and answered from the new table without a word. A new tool that hands out a
    table's rows or figures passes its result through `LostTables.noted`. ADR
    `2026_12_17_table_content_read_in_pages_within_one_answers_budget`. `RecordSelectionTools`
    (`select_knowledge_documents`) previews a selection with its estimate; with `period_start`/`period_end` it counts
    after the period, names the left-out paths and widens repeated date folders like the listing, except with
    `knowledge_documents.discovery`, whose entries are extracted as passed. `KnowledgeExtractionAgent` re-resolves its
    last valid call and applies the confirmed period, never the call's. Tables are wrapped in core's
    `ExtractedTableMarkup`, and `ExtractionHistory.condensed` (plus the pipe and the API on the way in) replaces earlier
    ones with a line.

Every stage is an event: `ToolEvent` per call (with the localized `label`) and `ToolCallsDecidedEvent` (decide),
`ToolApprovalRequestEvent` / `ToolApprovalResponseEvent` (a confirmation in the chat), `ToolCallApprovedEvent`,
`ToolResultEvent` (the pipe puts it into the tool's collapsible block), `ToolLoopIterationEvent` per round and
`ToolLoopStatusEvent` while gathering decides. The loop's state travels on those events (`ToolLoopState`, carrying the
set's name as `loop`), never in the run context, and the join fires once per iteration of its loop, because the
dispatcher re-triggers a step for every event of a type it takes as a list. What the user changed about the request
while a call asked them (a form) is noted per call in the run context (`RequestChanges`), apart from the words the user
typed (`RequestChange.user_words`), and `join_step` adds it to the end of the user's last message in the state, never as
a message of its own: `EarlierToolTurns.keep` and the condenser take the last user message as the start of the question.
Several sets may run one after another in a run; a step consuming `ToolLoop.Finished` tells them apart by
`finished.loop`. Chat clients send earlier answers as text only, so the calls and results behind each answer are kept
per thread (`EarlierToolTurns` in `ThreadContext`, keyed by the question and how often it was asked, the last five; an
answer without tools drops its entry) and put back in front of that answer when the loop starts on a later turn; without
them a model asked again about an attached file answers from its earlier wording instead of reading it. Within a run,
the thinking behind a tool call goes back to the model as `Message.reasoning_content`, only with tool calls and never
blank, since Kimi K2.6 now and then answers nothing without it; `join_step` drops it when the user corrects the request
in a form, and `EarlierToolTurns` does not keep it. Approval policies: never, every call, once per run, once per
conversation (remembered per tool and, in the thread context, per user, so a shared thread's members each approve; a
call let through by a remembered approval records that user as `approved_by`); `approve_every_call` never lets one carry
over. A once-per-run or once-per-conversation request offers choices (`ToolApprovalPrompt`: `ToolApprovalChoice`s, this
call only or the rest of the answer/conversation; `covers` names the covered tools in a sentence of its own, which a
closed select would cut off; the pipe preselects no choice and declines a confirmation without one); `_settle` remembers
only when the answer says `remember` and the stored request offered a remembering choice, so a plain yes approves the
call only. Coverage (`ToolApprovalCoverage`, one source for `covers` and the memory) remembers each covered tool the run
may use and whose own policy lasts at least as long as the approval, for the approval's scope
(`ToolApprovals.remember(..., within=)`; a once-per-conversation tool also runs on a run-scoped approval); a tool asked
more often than that, or never, is neither named nor remembered. Declines stay per tool. The model's `purpose` argument
(`ToolCallPurpose`: one line, at most 300 characters, labelled) goes on the request, never among the arguments
`summary_in` lists, and on `ToolEvent.purpose` for the status line; it never reaches the policy, `needs_approval` or the
choices. ADR `2026_12_18_sandbox_approvals_last_the_conversation_at_the_users_choice`. `gate_step` keeps each request in
the run context (`PendingToolApprovals`, by request id) and `approval_step` takes it back out, so only the stored
request runs, once, never the copy the client returns. A run asks one approval at a time (`PendingToolApprovals.queue` /
`next_to_ask`, a `set_if_absent` turn key): chat streams end at the first HITL request and only see later events, so a
second request published beside it was never shown and the run waited forever. The rest wait in the run context, oldest
first; `approval_step` asks the next after each answer, re-checking its policy so a just-remembered approval lets it run
unasked and a just-declined tool is declined unasked. `approval_step` also requires `responded_by` (stamped by the
distributor) to be the run's user, and re-checks `ToolAvailability` (declared, not disabled, toggle on), as `gate_step`
does. A tool the profile disables is never built (`ToolSet.function_tools(context, config)`). `run_command`,
`send_process_input`, `write_file` and `replace_file_content` default to `ONCE_PER_THREAD`; the approval picker labels
tools by their non-`never` default. At the limits the model answers without tools and a fixed notice says it stopped
early. The answering turn streams (`EventDisplayer.display_llm_stream(..., tools=...)`); text streamed before a tool
call moves into a collapsed thought and is not in the run's answer, so `decide_step` takes the text written since the
question out of the calling turns and gives it back in a closing user turn as text the user has not seen
(`prompt.unseen_text`; the loop's own messages keep the turns as written, and `ask_again` does the same). Without it
models that wrote the answer beside `display_file` ended with "the file is ready", or with nothing. Results are capped
only by `max_result_tokens`. When the conversation and the tool schemas outgrow `ConversationFields.input_budget`,
`start_step`/`join_step` set `ToolLoopState.needs_condensing`, and `condense_step` (precondition `outgrew_the_prompt`;
`decide_step` waits on `fits_the_prompt`) runs `ToolLoopCondenser` with the task model: the thinking before the latest
round dropped (no summary follows when that is enough), then earlier results summarised in place (every tool call keeps
its answer), then the turns before the request as one summary, the oldest results dropped only as a last resort; the
request is never touched, the latest round only when it alone is too long (its thinking goes before its results are
cut), and `ToolLoopCondensedEvent` shows it. The loop also condenses when its serialized state passes `STATE_BYTES`
(600,000; `ToolLoopCondenser.oversized`), because every iteration's event carries the whole state and NATS refuses an
event above its payload limit silently; then the oldest results are dropped until it fits. Results that together pass
`EVENT_BYTES` (900,000) are cut before that event, the longest first, with a note the model reads
(`ToolLoopCondenser.within_an_event`). A model now and then ends its turn without text, Kimi K2.6 most often right after
attaching its result files: a blueprint completing with the loop's reply takes it from `ToolLoop.written_answer(...)`,
which asks once more (`ask_again`: no tools, thinking off) and raises `EmptyAnswerError` when that is empty too, so the
run shows as failed; the Jira Assistant has a rule of its own. A gathering loop whose blueprint reads the calls
themselves passes `hands_back_results=False`, so `gathered` stays empty (the Knowledge Extraction Agent). Examples:
`playground/minimal_workflow/tool_loop_workflow/`, `playground/minimal_workflow/agent_tools_workflow/` and
`UniversalAgent`. ADR `2026_09_28_capabilities_and_the_conversational_spine`, amendment 2026-09-30.

**Inline citations**: every document an agent hands the model carries a short stable id (`CitationId` in core: `s` + six
hex digits, from the node's document id: the knowledge document, or the attached file's upload id) on its
`REFERENCE_DOCUMENT` tag, and the prompt (`lib.prompt.citations.instruction`) asks the model to cite it as `[s3f9a1c]`.
The display events that list those documents carry the same id: `AttachedFileEvent.citation_id`, and
`IngestedNode.citation_id` on `InOrderNodeCombinerEvent.grounding_nodes`, which is displayed for exactly that reason.
The OpenWebUI pipe rewrites the ids into the numbers Open WebUI links; other surfaces show the raw ids for now. A caller
rendering the answer where no source list exists switches citations off (`RAGStartEvent.cite_sources=False`, as the
e-mail drafts do).

**Capability steps** are `@staticmethod`s decorated with `@step` taking the blueprint instance first, so the dispatcher
calls them like methods. A capability declares `calls` (request → every outcome the call can end in: one or several
events, and the stop events that end the run there) and `required_config`; `CapabilityCatalog` composes only the steps a
blueprint's calls can reach, so an unused call is pruned from the graph. The dispatcher injects the run's config into
any parameter annotated with one of its bases: a step asks for `AgentConfig` for the identity and for the mixin for the
capability's fields.

**Validation** (`Agent.validate_workflow`, run by `AgentRunner`, pinned by
`capabilities/tests/test_capability_composition.py`) refuses a blueprint that would stall or crash: a step waiting for
an event nothing produces, a call outcome no step consumes (every outcome that does not end the run), a declared outcome
the capability's steps cannot emit, a stop the capability can end a call with but does not declare, two steps with one
name, or a config missing a required mixin. Every message names the obligation.

Every conversational blueprint runs this way: `RAGAgent`, `ExpertRAGAgent` (a `RAGAgent` subclass adding the expert
steps and overriding two), `LLMWrappingAgent`, `WebFetchAgent` (an `LLMWrappingAgent` subclass whose config requires web
fetch), `FewShotAgent`, `McpReactAgent` and `UniversalAgent` (which calls its capabilities only as tools).

**Notices** (ADR `2026_12_18_notices_shown_apart_from_the_answer`): what the user must know about how an answer came
about (knowledge left out for lack of access, an unreadable file or page, a table's documents read only in part,
anonymisation, a tool loop stopped at its limit) goes out as `EventDisplayer.display_notice(...)`, never as a chunk,
which every client would show as the answer. A step a model may run many times in one answer shows it through
`RunNotice.show_once(run_context, ...)`, once per run for the same items. The text the model reads still says what was
not read, but not "tell the user so". An agent another agent may ask keeps the sentences on its stop event
(`LLMStopEvent.notes`): clients never show them, and `AgentTools` hands them to the calling model after the answer under
`agent.agent_tools.result.notes` ("not yet shown to the user"), since a tool-called run's cards stay on its own thread.
`RAGAgent` names collections left out for lack of access only when the sufficiency guard finally rejects what it could
read (`remember_skipped` in `retrieve_step`, `note_remembered` in `context_sufficient_guard_step`); with the guard off
it has no verdict and names them on every answer.

## The @step Decorator

```python
@step(
    name=LocaleString(en="My Step"),  # UI display name
    description=LocaleString(en="Does X"),  # UI description
    icon="mage:magic-wand",  # Iconify icon
    precondition=my_precondition_fn,  # Async callable → bool
    max_executions_per_run=3,  # Limits re-execution in loops
    stop_on_error=True,  # Default: stop workflow on exception
)
async def my_step(self, event: InputEvent) -> OutputEvent: ...
```

Input events are inferred from parameter type annotations, output events from the return type. The decorator extracts
event metadata and stores it as function attributes — it does not modify the function itself.

## Step Dependency Injection

The dispatcher resolves `@step()` parameters by type annotation. Declare what you need, the dispatcher provides it:

| Type Annotation                          | What Gets Injected                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Event subclass (e.g., `MyEvent`)         | Matched from event history by type                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `AgentConfig` subclass                   | The merged runtime config for this run                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `StepConfig` subclass                    | Step-specific config extracted from AgentConfig                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `RunContext`                             | Per-run ephemeral state (Redis)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `ThreadContext`                          | Per-thread persistent state (Redis)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `Redis`                                  | The raw Valkey client, for cross-run state that needs `SET NX`/TTL                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `UserIdentity` or `UserIdentity \| None` | The invoking user, for per-user LLM cost attribution. Read from the start event's `user` field, which `StartEvent` declares, so a run started without one (a schedule) yields `None`. Annotate it `\| None` on programmatically-started blueprints, which may genuinely have no identity                                                                                                                                                                                                                              |
| `AccessChecker \| None`                  | The asking user's access rules, built from the run's user (role rules read live, tenant ceiling from the identity). `None` on a run without a user, so annotate it `\| None = None`. Scopes what a step reads to that user, e.g. `UserScopedRetrievers.split_by_access`. Holds the scope of the API token that started the run (ADR `2026_12_15_token_scope_travels_into_agent_runs`); a step that reads past the user, such as a profile not restricted to the user's access, still narrows by `access.scope_only()` |
| `EventDisplayer`                         | Emit display events for frontend visualization                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `LocaleHandler` or `AgentLocaleHandler`  | i18n handler in the run's locale                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `AgentMemory`                            | User and organization memory access. Built from the profile's own extraction model via `AgentConfig.memory_llm_model_name` (issue #1590), falling back to `MEM0_LLM_NAME`                                                                                                                                                                                                                                                                                                                                             |
| `AgentInstanceTopic`                     | NATS topic info for this event                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `AgentClassTopic`                        | NATS topic info (class level)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `PartialAgentTopic`                      | NATS topic info (partial/wildcard)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |

Source: `AgentDispatcher._get_parameter_value()` in `dispatchers/agent_dispatcher.py`.

## AgentConfig, Form Duality & Config Lifecycle

### Form Duality Pattern

`AgentConfig` inherits from `Form` — a dual-purpose Pydantic model. Every configurable field uses a union type:

```python
class MyAgentConfig(AgentConfig):
    temperature: Annotated[float | InputNumber, Field(description="LLM temperature"), Ge(0.0), Le(2.0)] = 0.7
    model_name: Annotated[str | InputText, Field(description="LLM model")] = "gpt-4"

    @classmethod
    def as_form(cls) -> Self:
        base = AgentConfig.as_form()
        return cls(
            **base.model_dump(),
            temperature=InputNumber(label=LocaleString(en="Temperature"), min=0.0, max=2.0),
            model_name=InputText(label=LocaleString(en="Model")),
        )
```

- **Form mode**: Fields hold `FormkitElement` instances → UI rendering. Created by `as_form()`.
- **Data mode**: Fields hold primitive values → runtime configuration. Created by `model_validate()`.
- **Configurable fields**: Set to a FormkitElement in `as_form()` — user edits in Admin UI.
- **Non-configurable fields**: Set to a primitive in `as_form()` — deployment-specific, baked in.
- **Only top-level fields are baked in**: `get_non_configurable_values()` does not walk nested groups, so a fixed leaf
  inside a group that also holds form elements never reaches a stored profile, and its field default applies at runtime.
  Force such a value with a non-raising `model_validator(mode="after")` on the blueprint config, as
  `KnowledgeExtractionAgentConfig.force_the_profile_boundary` does.

A base field that `AgentConfig.as_form()` deliberately leaves unset is the runner's business, not yours — `cron` and
`anonymise` today. That is why the override above stays correct without listing them: the runner injects the elements
via `for_discovery()` (`cron` for schedulable classes only, `anonymise` for every class) and puts them after the
blueprint's own settings, and a field whose value is not a form element is absent from both the rendered form and the
submission schema. With `anonymise` on, `AgentDispatcher` runs every step inside `GatewayGuardrails.requesting(...)`
(`RunAnonymisation`), so every LLM call built through `LLMConfig.to_llama_index()` asks the gateway to anonymise; a
helper that builds its own client must pass `GatewayGuardrails.requested()` itself.

### FormKit Elements

From `swiss_ai_hub.core.form.elements`:

- **Input**: `InputText`, `InputNumber`, `Textarea`, `Password`, `InputMask`, `InputOtp`
- **Selection**: `Select`, `MultiSelect`, `CascadeSelect`, `Checkbox`, `ToggleSwitch`, `ToggleButton`, `RadioButton`,
  `SelectButton`, `Listbox`
- **Specialized**: `ModelSelect` (LLM picker), `AgentSelector` (class+id cascading), `KnowledgeDatabaseSelector`,
  `VectorStoreInput`, `IconSelector`, `LocaleInput` (multi-language), `ColorPicker`, `DatePicker`, `Knob`, `Rating`,
  `Slider`
- **Layout**: `Group` (nested forms — auto-created from nested `Form` subclasses), `Repeater` (list of forms —
  auto-created from `list[FormSubclass]`)

### Form Constraints

Use form-aware constraints from `swiss_ai_hub.core.form.constraints` — NOT Pydantic's `ge=`, `le=`:

- `Ge()`, `Le()`, `Gt()`, `Lt()` — numeric bounds
- `MinLen()`, `MaxLen()` — string/list length
- `Pattern()` — regex validation

These are `AfterValidator`s that skip validation when the value is a `FormkitElement`.

### StepConfig

`StepConfig` is a marker subclass of `Form`. Fields of type `StepConfig` on `AgentConfig` are extracted by
`get_step_configs()` and injected into steps that declare the matching type as a parameter.

### The Config Lifecycle

1. **Definition**: Developer subclasses `AgentConfig`, annotates fields with `type | FormkitElement` unions, implements
   `as_form()`.

2. **Discovery**: `AgentRunner` receives `MyConfig.as_form()` at init. On discovery request:

   - `to_formkit_form()` → extracts FormKit elements for Admin UI
   - `get_non_configurable_values()` → pre-computes deployment-fixed values
   - `ConfigSpecs.from_form()` → `to_configurable_submission_model().model_json_schema()` → JSON schema
   - All published in `AgentClassDiscoveryResponseEvent` (form, specs, event specs, workflow graph)

3. **Storage**: Admin creates a profile via Admin UI. API validates submission against
   `agent_config_specs.config_schema`, saves to `AgentConfigEntityDocument` (MongoDB `agent_configs` collection) with
   `(agent_class, agent_id)` compound unique index. Secret fields (`Password`, `SecretFileInput`, found by
   `SecretFieldWalker` on the stored announced form) are stored encrypted and masked in every response (#1587).

4. **Runtime Fetch**: On each `StartEvent`, dispatcher calls `AgentConfigClient.fetch_config(agent_class, agent_id)` →
   NATS RPC (`aihub.rpc.config.agent.{class}.{id}`) → `AgentConfigResponder` (API side) →
   `AgentConfigEntityDocument.find_for_class_and_id()` → returns `config_data` dict, secrets still encrypted.

5. **Merge**: `Form.deep_merge(non_configurable_values, submitted_config)` → combines deployment-fixed values with
   user-configured values. Result stored in `RunContext`, secrets still encrypted.

6. **Injection**: `agent_config_type.model_validate(merged_dict)` reconstructs typed config in data mode. Injected into
   `@step()` methods that declare the `AgentConfig` subclass as a parameter. Secrets are decrypted only here, right
   before validation, so plaintext never reaches RunContext or Valkey.

**This runs on every dispatched event, before any step.** So a config-level validation error is not a validation error —
it stops the whole agent for that profile. The dispatcher reports it as an `ExceptionEvent` rather than letting it
escape (see below), but the rule for config authors is: **do not raise in a config `model_validator` for an invariant
only some code paths need.** Enforce it where it is used, inside a step, where the failure is scoped and visible. Note
also that the API cannot run such validators at save time at all — it validates submissions against a JSON Schema
rebuilt from the model, which cannot express cross-field rules — so a config violating one saves regardless. See ADR
`2026_08_07_agent_config_failures_surface_as_exception_events`.

Per-field constraints are different, and `Field(min_length=…, pattern=…)` is the tool for them: they *do* survive into
the JSON Schema, so they reject the bad save instead of reporting it once per run. `AgentRef` constrains both halves
that way for exactly that reason. The rule above is about cross-field validators, which the schema cannot carry.

## AgentRunner & AgentDispatcher

**AgentRunner**: Connects agent to infrastructure (NATS, JetStream, Redis, Milvus, MongoDB). Responds to discovery
requests. Subscribes to control events and delegates to dispatcher. Constructed with `agent_type` (the class) and
`agent_config` (form-mode instance from `as_form()`). Includes health check server.

```python
runner = AgentRunner(agent_type=MyAgent, agent_config=MyAgentConfig.as_form())
await runner.run_forever()
```

**AgentDispatcher** (extends `BaseDispatcher`): The core workflow executor.

- On `StartEvent`: fetches config via NATS RPC, deep-merges with non-configurable defaults, stores in `RunContext`
- Decrypts secrets lazily in `_decrypted`, right before `model_validate` and only at the secret paths. Only a config
  holding a value with the ciphertext prefix computes `secret_field_paths()` (cached per dispatcher) and needs
  `AIHUB_CONFIG_ENCRYPTION_KEY`; never compute it at construction, since configs that do not override `as_form()` cannot
  build a form. ADR `2026_11_02_agent_config_secrets_decrypted_at_validation`
- Redacts those secrets per step (`_secret_redactor`, a core `SecretRedactor` built from the step's own config, since
  one dispatcher serves many profiles at once): `AgentRunTracer` applies it to step-span inputs, outputs and error
  statuses, and `_report_step_failure` to the `ExceptionEvent` message and the log line, whose traceback is logged as
  redacted text when it would quote a secret
- For each event: finds waiting steps via `get_steps_waiting_for_event()`, checks preconditions, executes ready steps
- Builds kwargs via dependency injection (events from history + injected services)
- Instantiates a fresh `agent()` for each step execution (stateless)
- Publishes output events to JetStream (control) or NATS Core (display)
- Checks idempotency: skips if step was already called with same input events
- On `StopEvent`/`ExceptionEvent`: cleans up `RunContext`, marks completion. Handled **before** config resolution —
  teardown needs no config, and the `ExceptionEvent` below would otherwise hit the same failure it reports and never
  retire its run
- If a step raises, or publishing one of its results fails (e.g. `MaxPayloadError`, which `JSPublisher` does not retry),
  `_report_step_failure` publishes an `ExceptionEvent` for a `stop_on_error` step, so the run ends instead of waiting
  for an event the broker refused
- If the config cannot be fetched, merged or validated: publishes an `ExceptionEvent` and aborts the run, so the chat
  shows an error instead of hanging forever. The message and the log line carry field locations and reasons only — an
  agent config holds credentials (e.g. `ImapClientConfig.password`) and this text reaches the user's chat

## Topic Hierarchy

NATS subject format:

```
agent.{agent_class}.{agent_id}.{thread_id}.{display_id}.{run_id}.{event_type}.{event_name}.{event_id}
```

Topic classes form a narrowing hierarchy:

| Class                | Specificity | Description                                      |
| -------------------- | ----------- | ------------------------------------------------ |
| `PartialAgentTopic`  | Loose       | Wildcards allowed, for broad subscriptions       |
| `AgentClassTopic`    | Medium      | `agent_class` specified, `agent_id` may wildcard |
| `AgentInstanceTopic` | Tight       | Fully specified including `agent_id`             |

Topic managers mirror the hierarchy (`AgentTopicManager` → `AgentClassTopicManager` → `AgentInstanceTopicManager`),
constructing NATS subjects at each specificity level. See `packages/core/swiss_ai_hub/core/topic_managers/agents/`.

## Context Management

- **RunContext**: Per-run state in Valkey. Scoped to `(thread_id, run_id)`. 30-day TTL (safety net for orphaned runs).
  Cleaned up explicitly on StopEvent. Use for: loop counters, intermediate results, retrieved docs.
- **ThreadContext**: Per-thread persistent state in Valkey. Scoped to `thread_id`. No TTL — truly persistent. Use for:
  conversation history, user preferences, namespace selections. Persists across runs.
- Neither can be reconstructed from NATS events — they hold arbitrary agent-set data that only exists in Valkey.
- Both use `async get(key, default)` / `async set(key, value)` / `async delete(key)` API.
- Factory: `RunContext.for_topic(redis, topic)`, `ThreadContext.for_topic(redis, topic)`.

## Event System

- `ControlEvent` — workflow state transitions (dispatched via JetStream, consumed by steps)
- `StartEvent` — triggers a new run (subclass of `ControlEvent`)
- `CronStartEvent` — a cron-fired run. Handling it is what makes a blueprint **schedulable**: `AgentRunner` derives
  `is_schedulable` from the declared start events, exactly as `UserMessageEvent` derives `is_conversational`. Scheduled
  runs are system runs — `user` is `None` and the thread has no members, so a step must not depend on an initiating
  identity; take tenant context from the agent's own profile instead. You declare no schedule field of your own — `cron`
  lives on the `AgentConfig` base and `AgentRunner` injects the form element for schedulable classes only, so a
  non-schedulable blueprint offers no schedule and a schedulable one cannot mis-name it. The one thing the derivation
  cannot tell you: **every scheduled run of one profile shares one thread**, so `ThreadContext` persists across runs
  while `RunContext` does not — deliberate, but a step that assumed a fresh thread per run will see the previous run's
  state
- `StopEvent` — terminates a run (subclass of `ControlEvent`)
- `DisplayEvent` — observability (dispatched via NATS Core, consumed by API/frontend)
- `HumanInTheLoopRequestEvent` / `ResponseEvent` — HITL pause/resume
- `BotInTheLoopRequestEvent` / `ResponseEvent` — bot channel escalation
- `AgentInTheLoopRequestEvent` / `ResponseEvent` — agent-to-agent delegation
- `X.timeout` (`HumanInTheLoopInputTimeoutEvent` / `…ConfirmationTimeoutEvent` / `…ChatTimeoutEvent`,
  `AgentInTheLoopTimeoutEvent`, `BotInTheLoopTimeoutEvent`; one class per kind, and a custom helper overriding `timeout`
  gets its own, since steps match by exact class) — a request with `timeout_seconds` gets its timeout event scheduled as
  a NATS message (`InTheLoopDeadlines`) onto the run's own control subject; a step declaring it takes the fallback path,
  and the first of answer and timeout wins: the loser is dropped before it is stored, so the run's history never holds
  both, and the winner's redelivery passes again. A deadline is rounded up to the whole second and at most
  `InTheLoopTimeoutEvent.MAX_TIMEOUT_SECONDS` (28 days, inside the agent streams' 30-day message age). With
  `max_timeout_seconds` on an `AgentInTheLoopRequestEvent`, every step the delegate starts and every event it displays
  pushes the deadline back, up to that maximum (`InTheLoopDeadlines.extend`), so a delegate doing long work has to
  display something at least once per `timeout_seconds` (ADR `2026_12_23_delegation_deadlines_move_with_progress`). A
  delegated run's dispatcher answers its caller from `StartEvent.delegated_by` through JetStream when it ends, under the
  caller's own `response` / `exception` class names. ADR
  `2026_11_27_in_the_loop_deadlines_and_delegation_answers_through_jetstream`. A run started with a scoped API token
  hands its own user to every run it delegates to, and the delegate's dispatcher fails a delegated start outside that
  scope before fetching its config (ADR `2026_12_15_token_scope_travels_into_agent_runs`)
- Custom events: inherit from `ControlEvent`, define payload fields

**`UserMessageEvent` is a chat UI contract.** It is the entry point every chat interface (OpenWebUI, Teams, Slack,
WebChat) must publish and render. Keep its payload minimal — extending it (or subclassing it) raises the bar for every
chat client. If an agent needs a richer, non-chat entry payload (e.g. from a custom domain front-end or from another
agent delegating via `AgentInTheLoop`), subclass `StartEvent` directly and accept `UserMessageEvent | YourStartEvent` on
the relevant steps.

**Only accept a start event on a step it can actually trigger.** `get_start_events()` aggregates every event type in
every step parameter, so naming an event anywhere advertises it as an entry point of the whole agent — which is what
`AgentSelector(start_event=...)` filters its picker on. `NamespaceSelectionAgent` named `RAGStartEvent` on a parameter
it only ever *reads*, on a step that requires an approval response and so can only be reached from a chat message. The
event was unreachable, but the agent appeared in its own RAG-delegation picker, and selecting it made a profile delegate
to itself and hang forever (aihub-core-private#142). If a step merely needs to read whichever start event began the run,
annotate it with the events that can genuinely start the agent and nothing more.

## Structured LLM Output

`llm.astructured_predict(Model, prompt, ...)` takes the strict `response_format` path whenever the model declares
`supports_response_schema`. Strict mode puts **every** property into `required`, discarding the `= None` defaults the
schema declares — so a model that omits any field cannot emit `}` or EOS, pads whitespace to `max_tokens`, and returns
unterminated JSON. `ResilientOpenAILike` then retries the identical request, which cannot succeed. See ADR
`2026_07_13_response_format_as_default_structured_output`.

- **Name every field in the prompt.** This is the binding instruction. Rewording `description=` strings changes nothing
  — models do not act on them. A generic "include every field" is not enough either: name them individually, because the
  field a model drops is the one the prompt never mentions.
- **Say so when a field is one text but reads like a list** ("the table's columns as one text, never a list"). A model
  that wants to open a `[` the schema forbids can only emit blanks: gemma padded to the token limit in 5 of 24 readings.
- **Never write "only set if …" in a field description.** It tells the model to do exactly what strict mode forbids.
- **Cap `max_tokens` for small structured calls.** The model's full output budget is the cost of any deadlock — a
  four-field decision measures ~133 tokens against an 8192-token ceiling. Set it on the LLM instance or a `model_copy`;
  a per-call `max_tokens` is silently discarded because `OpenAI._get_model_kwargs` lets `self.max_tokens` win over the
  passed kwargs.
- **Degrade, don't crash.** Catch `ValueError` around the call and surface a localized sentence, as
  `determine_namespaces_step` and `rag_exception_step` do. One clause is enough for both shapes of malformed output:
  Pydantic's `ValidationError` subclasses `ValueError`, and `ResilientOpenAILike` raises it bare when the response
  carries no usable content. Let infrastructure errors keep propagating.

## i18n

- `AgentLocaleString.from_i18n_path()` for agent/step `name` and `description`
- Translation files: `packages/agent/swiss_ai_hub/agent/i18n/translations/agent/*.{locale}.yml` (4 locales: de, en, fr,
  it)
- `AgentLocaleHandler` extends `LocaleHandler` with agent-specific translation paths
- Injected into steps via DI: declare `t: LocaleHandler` or `t: AgentLocaleHandler` as a parameter

## Pre-Built Agents

| Agent                                | Purpose                                                      | Key Pattern                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ------------------------------------ | ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **RAGAgent**                         | Knowledge QA with retrieval                                  | Retrieval, reranking and grounding guards of its own; calls `Conversation.contextualize` and `Memory.recall`, composes one prompt per outcome once the guards decided (`assemble_prompt_step` via `rag/answer_prompt.py`: the profile's prompt, citation rule and rejection reason in the system head, the retrieved documents as the last block) and hands its outcome event to `Conversation.complete`; the answer step sends the composed history unchanged (#2007). `restrict_to_user_access` (field default off for stored profiles, form value on for new ones) narrows `retrieve_step` to the collections the asking user may read via core's `UserScopedRetrievers`, and ends with `RAGFailureReason.NO_ACCESSIBLE_KNOWLEDGE` when nothing is left; without it, a run started with a scoped API token is still narrowed to the token's scope (`UserScopedRetrievers.narrowing_checker`); runs without a user keep the profile scope. The previous turn's top grounding nodes are carried into the next turn only under the same token scope                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **LLMWrappingAgent**                 | Simple LLM chat passthrough                                  | Four steps: limit and contextualize, gather memory, files, knowledge and linked pages, compose the prompt, answer and complete                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **ExpertAskingAgent**                | Human expert escalation                                      | BotInTheLoop + iterative refinement + org memory                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| **ExpertRAGAgent**                   | RAG with expert fallback                                     | `RAGAgent` subclass: adds consent, delegation to the expert-asking agent and the expert-answer context, overriding the prompt (the expert reply as its context) and the answer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **FewShotAgent**                     | Pattern-matching with examples                               | Suitability guard and few-shot context of its own; the recalled memories join the prompt as system messages; the reject path completes with a streamed refusal                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **NamespaceSelectionAgent**          | LLM-driven knowledge routing                                 | HITL namespace approval + ThreadContext + RAG delegate; with `restrict_to_user_access` it offers only namespaces the asking user may read, and always only those an API token's scope names                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **RetrievalAgent**                   | Pure document retrieval (no LLM)                             | Retrieval-only, returns structured context                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **AnonymiserAgent**                  | Anonymise text by hand, restore the answer (no LLM)          | One step: a message carrying this thread's placeholders is restored, anything else is sent to core's `PresidioAnalyzerClient` and masked with `PlaceholderMap`, kept in `ThreadContext`; unknown placeholders are listed. A fixed title, no conversation or memory capability, and no LiteLLM access in compose                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **UniversalAgent** (`ee/`)           | One profile that picks its own tools                         | Three steps: instructions ahead of the conversation, `UniversalAgent.tools.run(...)` over `Knowledge`, `AttachedFiles`, `Memory`, `WebFetch`, `SandboxTools`, `UserFilesTools`, `KnowledgeDocumentTools`, `RecordSelectionTools`, `RecordExtraction` and `AgentTools` with the message's files, references and links, then `Memory.remember` + `Conversation.complete`; nothing loaded up front, condensing in the loop (issue #1937); the document tools, extraction and asking other agents (`agent_tools`) stay off until the profile enables them; with them on, the prompt adds `prompt.document_search` (keyword search for exact names, `rank_knowledge_documents` for descriptions, `extract_records` for counts and totals) and `extract_records` asks the request form (`ExtractionCallForm`) instead of a yes/no approval                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| **KnowledgeExtractionAgent**         | One table across many knowledge documents (issue #1888)      | `contextualize_step` (scope and glob named in the prompt, earlier tables condensed) → `discover_step`: in either mode `WholeScopeRequest.reading` lists the scope and `ExtractionRequestReading` reads the message in one structured call (columns, row condition, calculation, document kind, row and document terms, named collections/folders/files as collection and path criteria, document condition, `period_start`/`period_end`; a supplier, party or status is a document condition unless the rows carry it, a period on rows with their own date (statement lines, bookings, transactions, time entries) stays in `instructions` only, with no `period_start`/`period_end`, a year or any other period is never a location nor part of the condition but ISO days read once by `with_readable_period`; on the request's reading (`WholeScopeRequest.reading` → `read(..., widens_period_folders=True)`) and on a second reading whose dialog kept the Location (`ExtractionRequestAnswers.keeps_location`), `without_period_folders` replaces with `**`, after the named files replaced the model's places, the literal date folders of a `path_glob` (`PathDateParser.folder_dates`) whose date lies within the period and that no user turn writes as a path, so `invoices/2025/**` becomes `invoices/**` and `2025/**` the whole scope (e2e N1; a typed form Location, a regex and a folder dated outside or wider than the period stay; a file or folder path written into another dialog part still counts) (an unreadable one stays in the condition in words and narrows nothing; `{{ today }}` is in the prompt), a file the message names replaces the model's places; `ExtractionRequestPlainAnswer.selection` carries the period as `path_date_range`). A greeting or a question about the agent answers `not_a_table_request`; while a sample awaits confirmation a "yes" becomes `RecordExtraction.confirm_sample` without a form. Otherwise `ExtractionRequestForm.ask` keeps the reading in the run context and returns `ExtractionRequestFormRequestEvent` (a core `HumanInTheLoopQuestionsRequestEvent`): Location (the scope's collections, when several, and largest folders as the hint; an understood place that selects nothing is named before the user confirms, `WholeScopeRequest.unmatched`), Document Condition (always shown, "Every document" when none), Filter Condition, Values to extract, plus Exact and Semantic keyword(s) with `knowledge_documents.discovery` (six questions); a calculation is named in it and under the table (`ExtractionNotices.for_calculation`), never done → `confirm_request_step`: a typed no answers `messages.declined`; `ExtractionRequestAnswers` applies the dialog's options (a typed line naming a drop option, such as `Document Condition: Every document`, drops the part as well, the period included), and free text or a typed correction is read once more, with no second form; the confirmed reading is stored (`CONFIRMED_KEY`). Without discovery `WholeScopeRequest.extraction_of` extracts every document at the confirmed places (a place without documents answers with the scope's folders); with discovery a GATHER loop over `KnowledgeDocumentTools` + `RecordSelectionTools` gets the confirmed parts as the user's reply → `plan_step` (the last successful `select_knowledge_documents` call via `SelectionCall`, else `SelectionFallback` with the confirmed parts, path conditions only after a stopped search; `WholeScopeRequest.within` replaces its paths by the confirmed Location, the confirmed fields, document condition, instructions and row terms win, the confirmed period is set on the selection by `SelectedExtraction.of` whatever the model selected, and the confirmed exact keywords become `document_terms` when the model named none) → `complete_step` streams the preview and the summary and completes with them. The profile is the hard boundary: document tools forced on, `#` references only narrow, no "every readable collection", set by a validator on every load (profiles saved through the Admin UI store only form inputs, aihub-core-private#495)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **WebFetchAgent**                    | Answers from the web pages a message links                   | `LLMWrappingAgent`'s steps; `WebFetchAgentConfig` makes `web_fetch` required, so the form has no toggle and a `null` is refused. Templates: Article Summariser, Page Comparison                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **MemoryWriterAgent**                | System agent: async user-memory persistence (issue #1179)    | Non-discoverable; triggered by `MemoryStorageRequestedEvent` from every RAG/ExpertRAG run that stores user memory — the only storage mode since ADR `2026_09_11_async_user_memory_storage_as_the_only_mode`, which is why those blueprints no longer announce `StoreUserMemoryEvent` and why the writer is a hard runtime dependency of theirs. Rebuilds the origin agent's `AgentMemory` and writes off the chat critical path. The origin's extraction model travels on the start event as `origin_memory_llm` (issue #1590) — the writer has no config of its own, so without it every delegated write would silently fall back to the platform default                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| **ImapAgent**                        | Non-conversational IMAP mail agent (read/move + draft-reply) | Two independent, programmatically-started chains: **read/move** (`ReadMailStartEvent` → list unread → fetch the oldest message with S3-stored attachments → optionally move to the processed folder, creating that folder if it does not exist) and **draft** (`DraftMailStartEvent` → draft LLM replies for a batch of the oldest not-yet-drafted messages, `APPEND` to drafts, flag the source). Both chains order candidates oldest-sent-first before applying their limit (server `SORT DATE`, else client-side). Read-only IMAP (`BODY.PEEK`, source stays unread), at-least-once (append before flag), never sends. Grouped `ImapClientConfig`/`DraftEmailSettings` config in `packages/core/imap/`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| **EmailClassificationAgent** (`ee/`) | Non-conversational mailbox triage (issue #1637)              | Files every unread message into the folder for its category. Categories are a `MailCategory` repeater (name, folder, description) — the description is what the model classifies on. The model returns an *index* into the configured list, never a folder name, which is what contains prompt injection from untrusted mail. One route to the configured fallback folder: the model explicitly answering "none fit" (a self-reported confidence score was measured and removed — see the ADR). Filing is the dedup — every message leaves the inbox, so a re-run is a no-op and a half-failed batch is safe. One looping step (runtime-variable count), connection closed across the LLM calls. Never sends. **Schedulable** (issue #1638): the entry step accepts `ClassifyMailStartEvent \| CronStartEvent`, which is the whole opt-in — the `cron` field the scheduler reads lives on the `AgentConfig` base and is injected by `AgentRunner`, not declared here. Because scheduling makes overlapping runs reachable, a `MailboxRunLease` (`imap/mailbox_run_lease.py`, Redis `SET NX EX`; renew and release are Lua so the holder check and the write are one round trip) lets one run at a time hold a profile's mailbox — filing is only the dedup *between* runs, and mail stays unread until it moves. The work runs under `lease.heartbeat(...)`, which renews for as long as its body does anything, so the TTL bounds crash recovery rather than run length; per-phase renewal was not enough, since the batch fetch and the filing pass have no per-item hook. A lost lease raises `MailboxLeaseLostError` *before* filing — the only phase that mutates the mailbox. Released by whichever step returns the terminal `StopEvent`. **Drafts replies per category** (issue #1639): `MailCategory.draft_reply` opts a category in, and `draft_replies_step` (which replaced `finish_classification_step` — two steps on one event would both fire) appends a threaded draft per opted-in message; `finish_drafting_step` is the other terminal step. It reads each message back from the S3 archive rather than IMAP, because the UID died with the `MOVE` and a body has no business on a persisted event; filing, not a flag, is the dedup. Attachment text is optional (`include_attachments`), read through core's `DocumentExtractor`, which routes via `DocumentLoaderSelector` (PDF/image → MinerU, Office → MarkItDown, `.eml` → `EmlLoader`) and is asked `can_extract` first so an unreadable type costs no S3 fetch, floored at `min_attachment_bytes` so signature logos cost nothing, and a textless image is reported in the prompt's inventory rather than dropped. `DraftPromptBuilder` fits the prompt to `number_of_input_tokens`, sacrificing attachment extracts before trimming the body. **Bounded and isolated per message**: both prompts trim untrusted mail to a token budget (`TokenBudget` in `imap/token_budget.py`, shared by `DraftPromptBuilder` and `MailClassifier`) and cap the subject at `MAX_SUBJECT_CHARACTERS`, which lives in `packages/core/imap/mail_parser.py` beside the parser that enforces it, because the subject sits in the part neither trims. `MailClassifier.classify` and `ReplyDrafting._compose_one` never raise: a message that cannot be classified gets `ClassificationOutcome.FAILED` and is filed into `failure_folder`, and one that cannot be drafted is skipped. Both matter because filing is the only dedup — a raise before filing leaves the message unread, and `list_unread` re-selects it oldest-first on every run forever, blocking every message behind it. `MailTriageValidator.validate` now constructs the `DraftPromptBuilder` up front, so a budget too small to work fails before the batch is classified and filed rather than after. **Grounds drafts in the profile's knowledge agent** (issue #1720): `knowledge_delegation` supplies the agent that can answer from documents — `request_grounded_drafts_step` fans out one `RAGStartEvent` per drafted message via `AgentInTheLoop`, and with no knowledge agent the messages keep the local LLM path. `MailCategory.knowledge_namespaces` is a nullable `KnowledgeCollectionSelector` whose options are the collections the chosen RAG agent is itself configured for (a collection outside that set is dropped by `narrow_retrievers` and answers from nothing, which is why the picker is sourced from the agent and not from the catalogue). Left off (the toggle reads "Select Knowledge Collections", via the element's `toggle_label`/`toggle_help`), that category is answered from every collection the RAG agent retrieves from (an empty `selected_namespaces`); turned on, from the pairs it names and no others, several per database included. The pre-pair shape (`knowledge_databases` plus a per-category `knowledge_namespace` string) is carried over once, at API startup, by `PrePairKnowledgeCollectionMigration`, which also deletes the old keys — read at runtime they narrowed a category an admin had switched to every collection back to its old one (aihub-core-private#299), because the edit form round-trips keys it does not render. A category holding `knowledge_namespaces` at all, `null` included, is the admin's choice and is never carried over. Each delegated run is framed in the message's own language: `MailLanguageDetector` (`imap/mail_language_detector.py`) asks the drafting model for a one-token label, and a detected language both sets the delegated `locale` and leads the drafting prompt with a reply-language directive — the locale alone changed nothing against a one-language drafting prompt, and the directive must sit in the system prompt, since in the user message it leaked into the condensed search query. An undetectable language keeps the prompt as written and the run locale. `KnowledgeCollectionValidator` still fails the run up front on a collection the catalogue no longer holds. Both paths converge on one `MailBatchDraftedEvent` in `collect_and_draft_step` so `finish_drafting_step` stays the single terminal step. The join is the engine's runtime-variable one — a `list[AgentInTheLoop.response \| AgentInTheLoop.exception]` parameter plus a precondition counting *distinct* `request_event_id`s with `>=` (never `==`: at-least-once delivery can overshoot, and `FixedList` needs a compile-time N). Every outcome yields a draft — `RAGFailureStopEvent` gets `no_information_draft`, an AITL exception gets `grounding_failed_draft` — because filing is the only dedup and a message with no draft would sit in neither state. Each delegation has `timeout_seconds` (`grounding_timeout_seconds`), and an `AgentInTheLoop.timeout` gets the failure draft too. `MailboxRunLease.reacquire` takes a lapsed-but-free lease back before appending, because the unbounded delegation window has no step body to heartbeat from and the mail is already filed by then. |
| **JiraAgent**                        | Answers from the live tickets of its Jira projects (igs#28)  | Chat blueprint on `Conversation` only, with no meta-question gate (`contextualize` without the message). `write_query_step`: the model writes a JQL condition (`JiraQueryWriter`, structured `JqlReading`, `max_query_attempts`), which core validates alone and then combined with the projects and the admin's `mandatory_filter` (`JiraSearchSession.check`); Jira's text goes back to the model, never the chat, and a version or ticket key the user named that does not exist ends the turn (`unknown_value`) instead of being swapped or dropped (a version lying only inside a longer existing one, "1.0" in "1.0.3", is the model's and corrected, `JiraUnknownValue.named_in`; one the projects lack that a clause selects by is sent back even after Jira accepted it, `missing_selected_versions`, and ends the turn as `unknown_value` when the model keeps writing it). A request that names no version searches the tickets' text for single words in its language, English and German (`prompt.query_word_search`, left out for a tool call, where code compares the words); an empty result names those words (`JiraUnknownValue.searched_words`). The query model reads each project's Jira name and listed issue types (`JiraSearchSession.project_details`); a project word that is a word of a permitted project's name ("aihub-core" for GHC "GitHub aihub-core (import)") is corrected once per clause to its keys, a negated clause keeps its negation, and any other project the user named ends the turn (`JiraUnknownValue`); in a profile with several projects, a request naming some of them must be restricted to them by one top-level `project in (…)` (`JiraUnknownValue.restricts_to`), and a word or restriction the model never fixes ends with `invalid_query`. A rejected issue-type value may be replaced with a listed type, a rejected status, label or component clause only removed. What the corrections did to a value the user named is said in code, not left to the model: `JiraUnknownValue.rejected_values` reads Jira's English "does not exist" sentences (never versions, projects or ticket keys), the writer keeps the values the user named (`JiraRejectedValue.named_in`), and on acceptance each becomes a `JiraQueryNote` on `JiraQueryWrittenEvent.notes` (clause dropped, exclusion dropped, narrowed, replaced, moved to a text search, read as a project, field unknown), plus one per project word read and one for issue types the request does not name (`JiraIssueTypeReading`). Each note is a fixed localized sentence shown as a `query_reading` notice beside the answer, and beside the `no_matches`, `too_many_results` and `selection_too_large` refusals only (`JiraErrorReply.with_notes`), kept on the stop event's `notes` for a calling agent (`JiraNotices`, `JiraAgentReply.answered`), and an English fact in the answer prompt; a JSON-schema caller gets the notices too. The framing carries the counts by type and by status (`JiraTicketBlock.counts`) and still asks the model to disclose what the code cannot see; a ticket Jira's status category says is not done (`JiraTicket.done`, never the status name) is marked `done="no"`, and only then one framing sentence (`_NOT_DONE`) forbids presenting it as delivered; when the condition selects two or more fix versions the tickets carry (`JiraUnknownValue.named_versions`), the block is grouped by fix version, then type. A request about comments, attachments, change history, reporter or assignee gets a `fields_not_read` notice (`JiraUnreadFields`). `answer_step` reads every matching ticket (`capped_jira()`, `max_tickets`), and puts them all in the leading system message (`JiraTicketBlock`) or refuses the turn (`JiraTicketBudget`: `selection_too_large`, `item_too_large`); the history gives way first (`NewestTurns`). The answer is held to `max_answer_tokens`, and a `length` stop gets an `answer_cut_short` notice; the streamed and stored answer is the model's text alone. With a response schema, a `length` stop with text that does not validate against it is refused as `selection_too_large` instead (`json_cut_short`), its query notes shown as notices like any noted refusal, since the schema correction could close the JSON early and leave tickets out; whole JSON only padded up to the limit is passed on, and a JSON answer gets no `answer_cut_short` notice. Without a schema, a `length` stop with no text (blank space counts as none) is refused as `selection_too_large` (`answer_cut_short_empty`), not handed on blank. Every outcome without an answer is a `RefusalStopEvent` with its `RefusalReason` (`JiraErrorReply`). Templates: Release Notes, Ticket Quality Review, Ticket Questions.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

Each agent has: `agents/{snake_name}/` (implementation), `app/{snake_name}/main.py` (entry point),
`agents/{snake_name}/tests/` (BDD tests). The agents marked `ee/` are enterprise agents: they live in the `ee/` package
under the bbv AI Hub Enterprise License (see `ee/CLAUDE.md`) and build on this SDK through its public interfaces.
Nothing in this package imports them.

**System (non-discoverable) agents**: set `discoverable: ClassVar[bool] = False` on the agent class so the runner skips
discovery — the agent never registers a user-facing blueprint in the Admin UI but still subscribes to and processes its
control events. Used for programmatically-triggered agents like `MemoryWriterAgent`. Such an agent's config bakes its
identity as non-configurable primitives in `as_form()` (agent_id/name/description as plain values, not FormKit
elements), so `deep_merge(non_configurable, {})` yields a valid runtime config with no `agent_configs` DB record — no
config seeder needed.

### Jira Assistant: two ways of answering

`JiraAgentConfig.use_tool_loop` picks the flow by step preconditions. The table row above describes a profile without
tool loop mode (the default, for release notes and reviews). With tool loop mode (Ticket Questions template, ADR
`2026_12_25_jira_agent_answers_step_by_step_with_numbers_from_code`) is `start_loop_step` → `ToolLoop` →
`complete_loop_step`, with the three read-only tools of `JiraTools`: `find_tickets`, `count_tickets`, `read_tickets`.
The loop's limits are fixed in code: `JiraToolLoopConfig.as_form` keeps them out of the form, and `JiraAgentConfig`
ignores a stored `tool_loop`. When you change this flow, keep to these rules:

- **Every number comes from code.** Totals, groups, shares, differences and sums (`JiraTicketCount`, `JiraTicketGroups`,
  `JiraTicketShares`, `JiraValueSums`) leave a tool as finished lines, with what they do not cover beside them. A number
  that would mislead is refused (`JiraCallRefusedError`), and a value that cannot be read fails the call. Name in a
  result only advice the next call accepts.
- **A field that was not loaded is an error, never "empty".** A tool's arguments decide which `JiraTicketField`s Jira is
  asked for; add a field to `JiraCountRequest.ticket_fields` (or the finder's) before you read it from a ticket.
- **The model says which tickets in plain words.** `JiraTicketSelection` lets the same `JiraQueryWriter` write the JQL.
  Names of people, words in titles and past changes are arguments that code compares, because Jira answers an unknown
  name with no ticket and no error.
- **What a user must know is a notice from code** (`JiraLoopNotices`), never left to the model. Each call leaves a
  `JiraCallRecord` in the run context, and `JiraLoopEnding` decides from those (`JiraToolOutcomes`) between an answer
  and a refusal.
- **An empty answer is asked for once more, only after a look-up** (`JiraLoopEnding.needs_text`, `ToolLoop.ask_again`):
  without results the model would make tickets up.
- **With a fixed filter, one fixed sentence shows it,** to the model (`JiraTicketSelection.FILTERED`) and to the user
  (`sees_filtered`). No number is adapted to what the filter leaves.
- **JQL a user typed is copied, not rewritten.** The model gives it in `typed_jql`; code refuses what does not stand
  word for word in a message of the user (`JiraLoopQuestion.holds`).

`start_loop_step` sets two keys that `ToolLoop` reads from the run context, open to any blueprint:
`ToolLoop.TICKET_SITE_KEY` (the address a ticket link must have; a link to another one is corrected) and
`ToolLoop.EARLIER_TURNS_SCOPE_KEY` (earlier results of the thread come back only while it is the same: here the site,
account, projects, filter and additional fields). Tests script the model and Jira (`tests/jira_tool_bench.py`,
`jira_loop_bench.py`, `jira_agile_bench.py`); `tests/whole_results.json` records whole results, text for text.

## Playground

- `playground/agent/` — Production-like agents (bot_in_the_loop_agent, hitl_demo_agent, cron_demo_agent)
- `playground/minimal_workflow/` — **START HERE**. Self-contained pattern examples: `simple_workflow`,
  `conditional_workflow`, `human_in_the_loop_workflow`, `agent_in_the_loop_workflow`, `fan_out_workflow`,
  `precondition_workflow`, `bounded_loop`, `context_workflow`, `configured_workflow`, `custom_start_stop_events`,
  `discoverable_workflow`, `displaying_workflow`, `multi_locale_workflow`, `optional_workflow`,
  `organization_memory_workflow`, `semantic_workflow`, `user_memory_workflow`, `multistep_human_in_the_loop_workflow`,
  `tool_loop_workflow`, `agent_tools_workflow`, `long_running_agent`, `llama_index_workflow`, `mcp_react_workflow`
- `playground/performance/` — Load testing with PerformanceTestingAgent

## Testing

- BDD with pytest-bdd: `.feature` files (Gherkin) + `test_*.py` (step implementations)
- `AgentTestRunner` (extends `AgentRunner`): sandboxed test environment with `test_run()` context manager
- Mocks the config client so tests don't need the API running
- `@async_test` decorator from `swiss_ai_hub.core.testing.asyncio_utils.bdd` wraps pytest-bdd steps for async
- Pattern: `Given` creates runner → `When` sends event via `send_event_from_topic()` → `Then` asserts
  `has_start_event`/`has_stop_event`/`get_events_of_class()`
- `wait_for_event(event_class, timeout)` for async assertions
- `ensure_dependent_agent_stream(agent_class)` for agent-in-the-loop tests
- Test markers: `self_hosted`, `slow`, `integration`, `experimental`, `flaky`

## New Agent Checklist

1. Create agent class inheriting `Agent`, set `name`/`description`/`icon` with `AgentLocaleString`
2. Add `@step()` methods consuming/producing events
3. Create `AgentConfig` subclass with `as_form()` (form duality)
4. Create custom events inheriting `ControlEvent`/`StartEvent`/`StopEvent`
5. Add i18n translations in `packages/agent/swiss_ai_hub/agent/i18n/translations/agent/`
6. Create `app/my_agent/main.py` entry point with `AgentRunner`
7. (Conversational agents) Derive the config from `MemoryFields` and `ConversationFields`, call
   `Conversation.contextualize` from the entry step, `Memory.recall` and `Conversation.compose` as needed, and return
   `[Memory.remember(...), Conversation.complete(...)]` from the answer step (see the Capabilities section above)
8. Write BDD tests with `AgentTestRunner`
9. Run `make test`

## Essential Files

**SDK Framework**:

- Agent base: `packages/agent/swiss_ai_hub/agent/agents/agent.py`
- Step decorator: `packages/agent/swiss_ai_hub/agent/workflow/decorators/step.py`
- Precondition decorator: `packages/agent/swiss_ai_hub/agent/workflow/decorators/precondition.py`
- AgentDispatcher: `packages/agent/swiss_ai_hub/agent/dispatchers/agent_dispatcher.py`
- AgentRunner: `packages/agent/swiss_ai_hub/agent/runners/agent_runner.py`
- AgentTestRunner: `packages/agent/swiss_ai_hub/agent/runners/agent_test_runner.py`
- RunContext: `packages/agent/swiss_ai_hub/agent/context/run/run_context.py`
- ThreadContext: `packages/agent/swiss_ai_hub/agent/context/thread/thread_context.py`
- AgentLocaleString: `packages/agent/swiss_ai_hub/agent/i18n/agent_locale_string.py`
- AgentRunTracer: `packages/agent/swiss_ai_hub/agent/tracing/agent_run_tracer.py`

**From packages/core** (config & form system):

- DispatchableWorkflow: `packages/core/swiss_ai_hub/core/workflow/dispatchable_workflow.py`
- AgentConfig: `packages/core/swiss_ai_hub/core/agents/agent_config.py`
- Form base: `packages/core/swiss_ai_hub/core/form/form.py`
- FormKit elements: `packages/core/swiss_ai_hub/core/form/elements/`
- Form constraints: `packages/core/swiss_ai_hub/core/form/constraints.py`
- ConfigSpecs (announced schema, shared with processes and ingestors):
  `packages/core/swiss_ai_hub/core/form/config_specs.py`
- AgentConfigClient (RPC): `packages/core/swiss_ai_hub/core/rpc/agent_config_client.py`
- AgentConfigEntityDocument: `packages/core/swiss_ai_hub/core/persistence/agents/agent_config_entity_document.py`
- EventDisplayer: `packages/core/swiss_ai_hub/core/displayers/event_displayer.py`
- AgentMemory: `packages/core/swiss_ai_hub/core/generative_ai/memory/agent_memory.py`
- Topics: `packages/core/swiss_ai_hub/core/topics/agents/`
- Topic managers: `packages/core/swiss_ai_hub/core/topic_managers/agents/`

**From packages/api** (config responder):

- AgentConfigResponder: `packages/api/swiss_ai_hub/api/rpc/agent_config_responder.py`

**Reference implementation**:

- RAGAgent: `packages/agent/swiss_ai_hub/agent/agents/rag_agent/rag_agent.py`
- RAGAgentConfig: `packages/agent/swiss_ai_hub/agent/agents/rag_agent/configs/rag_agent_config.py`
- Self-awareness step functions: `packages/agent/swiss_ai_hub/agent/self_awareness/self_awareness_step_functions.py`
- Shared mailbox step functions: `packages/agent/swiss_ai_hub/agent/imap/step_functions.py` (`do_list_unread`,
  `do_list_unread_above` for the unread mail above an `InboxWatermark` position, `do_fetch_and_archive`,
  `do_file_message` for one message, `do_file_messages` for a whole batch on one connection — used by both mailbox
  blueprints). `do_fetch_and_archive` archives and strips each message before fetching the next, so the returned
  `parsed` carries no raw or attachment bytes for a batch caller to hold across its LLM calls; pass `skip_vanished=True`
  to drop a UID another client expunged mid-run instead of failing the whole batch
- Self-awareness gate: `packages/agent/swiss_ai_hub/agent/self_awareness/meta_question_gate.py`

**Playground patterns**: `playground/minimal_workflow/`
