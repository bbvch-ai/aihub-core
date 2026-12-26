# packages/api - REST API, WebSocket Gateway & MCP Server

**Purpose**: FastAPI REST API + WebSocket gateway + MCP server. Bridges frontends and external clients to Swiss AI Hub
services via the Swiss AI Agent Protocol.

## Scope Responsibility

HTTP endpoints, real-time WebSocket events, agent/process discovery, thread management, authentication enforcement,
protocol conversion (NATS events ↔ REST/WebSocket/SSE/OpenAI). NOT business logic — delegate to services.

## Folder Structure

```
packages/api/
├── app/main.py                 # Production entry — registers all controllers
├── swiss_ai_hub/api/
│   ├── routes/                 # Controllers + Services + DTOs (by domain)
│   │   ├── agent/              # Agent class/instance management
│   │   ├── thread/             # Conversation management
│   │   ├── user/               # User profiles, dashboards
│   │   ├── openai/             # OpenAI-compatible chat/embeddings/audio/images
│   │   ├── event/              # Event streaming + WebSocket endpoint
│   │   ├── process/            # Process orchestration
│   │   ├── knowledge/          # Vector DB / RAG operations
│   │   ├── memory/             # User & organization memory
│   │   ├── evaluation/         # Dataset & evaluation management
│   │   ├── role/               # Permission & role management
│   │   ├── schedule/           # Schedules: system (admin) and personal (owner's message to a chat agent) cron runs
│   │   ├── incident/           # Incident reports filed as GitHub issues (404 unless IncidentSettings.enabled; form = core incident_form.yml)
│   │   ├── user_knowledge/     # My Files: a user's own sandbox home (list/read/upload/rename/move/delete, confined to the home)
│   │   ├── tenant_admin/       # Sysadmin tenant metadata management (list/configure/update/delete tenants)
│   │   ├── file/               # File upload/download
│   │   ├── model/              # LLM model access
│   │   ├── notification/       # User notifications
│   │   ├── token/              # API token management
│   │   ├── translation/        # Translation service
│   │   ├── suite/              # Suite management
│   │   ├── health/             # Health & readiness checks
│   │   ├── i18n/               # Locale endpoints
│   │   └── parsing/            # Document parsing (MinerU)
│   ├── services/               # Dynamic endpoint discovery (NATS-based)
│   ├── request_limits/         # Request body-size middleware (API_REQUEST_* settings)
│   ├── events/                 # EventModelCreationService (Jambo)
│   ├── rpc/                    # NATS RPC responders (agent/process config)
│   ├── sockets/                # WebSocket manager, sender, event wrapping
│   ├── runners/                # ApiRunner, ApiTestRunner, simulation runners
│   ├── i18n/                   # Locale handling, translations, middleware
│   ├── pagination/             # PageNumber, PageSize types
│   ├── persistance/            # Event persistence to MongoDB
│   ├── audio/                  # Audio chunking service
│   └── testing/                # Auth bypass utilities for tests
├── playground/testing/          # Interactive test server + test suite
│   ├── main.py                 # Dev server entry point
│   └── tests/                  # All API tests (by domain)
├── Makefile                    # run-dev, run-prod, test, pr-ready
└── Dockerfile                  # Production container build
```

## API as an SDK

`packages/api` serves dual purposes: it IS the production API, and it's an importable Python package. End-users can
import controllers from `swiss_ai_hub.api.routes.*`, mount them on an `ApiRunner`, and build custom APIs with any subset
of endpoints.

**Production API**: `app/main.py` registers all controllers and creates the app. New controllers MUST be registered
here, otherwise they won't be served. `runner.create_app()` also mounts an MCP server at `/mcp`, making the API
available as a Claude Code MCP tool for testing.

**Tenant-scoped routing**: Controllers extending `TenantScopedController` are mounted under `/api/v1/{tenant_id}/` and
include `{tenant_id}` as a path parameter in the OpenAPI spec (injected via a schema hook). The `{tenant_id}` is either
a concrete MongoDB ObjectId or `"active"` (resolves to the user's persisted active tenant). Global controllers extending
`Controller` directly (e.g., `MyTenantController`, `HealthController`, `TenantAdminController`) are mounted without a
tenant prefix. Three auth dependency patterns are available on the `Controller` base class:

- `user_with_permission(template)` — for tenant-scoped endpoints; checks the AccessChecker template against the acting
  tenant's rules.
- `authenticated_user()` — for global endpoints that any authenticated user may hit. A scoped API token still needs the
  controller's `aihub.user.service.<name>` rule in its scope.
- `sys_admin_user()` — for sysadmin-only endpoints; gates on `UserIdentity.is_sys_admin` (the `AIHubSysAdmin` Keycloak
  realm role) and returns 403 otherwise. Used by `TenantAdminController`.

`OpenaiController`'s `/mods` endpoints require `OpenWebuiAuthHandler` (service token plus signed user headers) and the
OpenAI service permission. `POST /configuration` resolves current tenant selections and returns a deterministic revision
of tenant, host compatibility and ordered enabled mods/settings; the administrator save counter is excluded. Publication
GET/HEAD routes require JSON `X-AIHub-Mod-Compatibility` and authorize only an exact current selection. HEAD checks the
selected publication without reading S3. The normal browser auth dependency must not be substituted here: source
archives are for the native backend, with no browser source route. Backend execution captures current selections per
operation; browser view nonces correlate events, not authorization.

**Tenant states**: Tenants now have three observable states surfaced by `TenantAdminController` — **Active** (Keycloak
group + metadata), **Orphaned** (metadata-only, group missing), **Unconfigured** (group exists, no metadata). The
`TenantState` enum lives at `routes/tenant_admin/dto/tenant_state.py`. Attaching metadata to an Unconfigured group
("configure tenant") promotes it to Active and adds the Superuser as a member of the Keycloak group (per ADR
`2026_04_15_superuser_added_to_every_new_tenant`).

**Commands**: `make run-dev` (uvicorn with hot reload on :8000), `make run-prod` (gunicorn multi-worker).

**Docker**: `Dockerfile` builds the production image using `make run-prod` as entrypoint. End-users can also build their
own Docker image importing only the controllers they need.

## Controller-Service-DTO Pattern

**Controller** → HTTP endpoint definition, auth, routing. Fluent builder returning `Self`. **Service** → Business logic
with `@staticmethod` + `@trace_fn`. Stateless. Calls entities for persistence. **DTO** → Pydantic v2 models.
`@classmethod` factories (`from_entity()`, `from_discovery_event()`). `in_locale(t)` for localization. **Entity** →
MongoEngine documents with repository classmethods (lives in `packages/core/persistence/`).

Controllers must define class attributes: `name` and `description` via `ApiLocaleString.from_i18n_path()`, plus `icon`
(Iconify identifier). See `routes/agent/agent_controller.py` for the reference implementation.

Registration in `app/main.py`:

```python
runner.mount(MyController(auth=auth).create_resource().get_resource().delete_resource())
```

## FastAPI Dependencies

Custom dependencies injected via `Depends()` and `Security()` — use these in every endpoint:

| Dependency                                        | Provides                          | Source                                          |
| ------------------------------------------------- | --------------------------------- | ----------------------------------------------- |
| `Security(self.user_with_permission(template))`   | `UserIdentity` + permission check | `Controller` base class                         |
| `Depends(use_locale)` / `use_locale_ws`           | `ApiLocaleHandler` (i18n)         | `packages/api/i18n/dependencies/`               |
| `Depends(use_nats)` / `use_nats_ws`               | NATS client                       | `packages/core/swiss_ai_hub/core/dependencies/` |
| `Depends(use_external_agent_event_distributor)`   | Publish events to agents          | `packages/core/swiss_ai_hub/core/distributor/`  |
| `Depends(use_external_process_event_distributor)` | Publish events to processes       | `packages/core/swiss_ai_hub/core/distributor/`  |
| `Depends(use_s3)` / `use_s3_public`               | S3 client (internal / presigned)  | `packages/core/infrastructure/s3/`              |
| `Depends(use_milvus)`                             | Milvus vector DB client           | `packages/core/infrastructure/milvus/`          |
| `Depends(use_redis)`                              | Redis/Valkey client               | `packages/core/infrastructure/redis/`           |
| `Depends(use_vector_store_factory)`               | Vector store creation             | `packages/core/infrastructure/milvus/`          |
| `Depends(use_ws_manager)` / `use_ws_manager_ws`   | WebSocket connection manager      | `packages/api/sockets/`                         |

All infrastructure clients are initialized in `runners/lifetime/lifetime_manager.py` and stored in `app.state`.

## Error Responses

Services keep failing fast — they raise `HTTPException` for their own rejections (403, 404) and let everything else
propagate. What must not propagate out of the app is a model-gateway error: every LLM/STT/TTS/embedding call goes
through the OpenAI SDK, whose exceptions are not `HTTPException`, so unhandled they became Starlette's plain-text 500 —
no cause for the caller, and a span naming only the exception type, never the upstream message that says what to fix.

`ModelGatewayErrorHandler` (`packages/core/swiss_ai_hub/core/exceptions/model_gateway_error_handler.py`, registered once
in `Runner._get_api_app` so every service inherits it) translates them: it unwraps the upstream `error.message`, passes
through only the statuses a caller can act on (400/413/422/429) while mapping this deployment's own faults (401/403/404,
all 5xx) to 502 and upstream timeouts to 504. The response body carries the message under **both** `detail` and
`error.message` — platform clients read the former, the OpenAI-compatible clients this API emulates (OpenWebUI, OpenAI
SDKs) read only the latter.

Every one of these failures marks the current span `ERROR`. Handling the exception is what makes that necessary — it
never propagates out to the instrumentation's exception branch — and it deliberately includes the 4xx that OTel's
server-span convention would leave `UNSET`: passing an upstream status through means a 4xx here can just as well be a
model name this deployment got wrong. Log level is the narrower signal — `ERROR` with the traceback for what an operator
must fix, `WARNING` for the three statuses they cannot act on (413/422/429), which also keeps a rate-limit storm from
flooding the log pipeline.

On the OpenAI-compatible routes (`/openai/`), `OpenaiErrorHandler` (`routes/openai/openai_error_handler.py`, registered
in `ApiRunner._get_api_app`) gives the platform's own `HTTPException`s and validation errors the same shape: an OpenAI
`error` object next to the unchanged `detail`, and `400` instead of `422` for a request it cannot accept. Every other
route keeps FastAPI's default responses. A streamed agent answer that fails ends with an `error` event, not answer text.

New upstream integrations that raise their own SDK exception types belong in the same place — do not wrap service calls
in try/except to compensate.

**The one deliberate exception** is `OpenaiService.stt`, because one failure there is not a failure at all. The
transcription provider reports "I found no speech in this audio" as an HTTP 500 whose body reads
`Transcription failed: 0` — the `0` is a segment count, not a status. Measured against the provider on 2026-09-04:
silence, a 440 Hz tone and white noise all return it; 1.3 s of speech at -24 dBFS transcribes fine. So it is a verdict
on the audio, and it is the same verdict `AudioChunkingService.contains_speech` reaches locally for silence — where this
API already answers with an empty transcript, as OpenAI's own API does.

`stt` therefore catches exactly that classified cause (`ModelGatewayErrorHandler.is_untranscribable_audio`, never a bare
`APIStatusError`) and treats the chunk as holding no speech: it keeps the chunks that did transcribe, and returns an
empty transcript when none did. Everything else re-raises untouched — a misconfigured model or an expired key is not a
verdict on the audio, and answering it with an empty transcript would report "nobody spoke" for a deployment that
transcribes nothing. Two things make the silence recoverable afterwards, since a transcript quietly missing a passage is
worse than a failure: each such chunk logs the provider's verbatim message (it carries the upstream request id, the only
handle for asking the provider about it), and a summary logs how many of the recording's milliseconds are not in the
transcript.

`contains_speech` stays as a pre-filter rather than the whole answer: it detects sound at -40 dB, where the provider
detects speech, so tone and noise pass it and are rejected upstream.

## Language of Plain Model Chats

OpenWebUI's own OpenAI connection forwards no language header, so its filter `aihub_language_filter.py` puts the user's
language into the body as `locale`. `ChatCompletionRequest.localized` applies it over the header's locale, for the
model-identity prompt and the API's own texts. It is never sent to LiteLLM.

## Plain-Model Output Limit

`OpenaiService.chat_completion` (direct calls to a model, not an agent: OpenWebUI's own OpenAI connection, add-ins, API
tokens) caps `max_tokens` / `max_completion_tokens` at the model's `max_output_tokens` from LiteLLM's `/v1/model/info`,
and sets `max_tokens` to it when the caller sent neither. Agents already request that ceiling on every call
(`LLMConfig.to_llama_index`). Without it a reasoning model thinks until the provider's window is full: one call to
Qwen3.5 on aihub-be reasoned for eleven minutes and answered nothing (aihub-incidents#72). A model that declares no
`max_output_tokens` (one added through LiteLLM's UI) gets no cap.

Input and output share the provider's window, so a chat longer than `max_input_tokens` has less room than the ceiling
and the provider rejects it with "maximum context length". The default limit is then dropped and the call sent once more
without it, which is how it worked before the limit existed. A limit the caller set is never dropped.

A call that still ends on `finish_reason: "length"` with no content or tool call gets
`api.common.output_budget_exhausted` as its answer (one extra chunk before `[DONE]` when streamed, the message content
otherwise), but only when the caller set no output limit and asked for no `response_format`, `tools` or `functions`.
Title generators and JSON callers keep the empty answer they handle. A partial answer cut off by the limit is left as it
is.

## i18n System

**Hierarchy**: `LocaleString`/`LocaleHandler` (packages/core) → `ApiLocaleString`/`ApiLocaleHandler` (packages/api
extends with API-specific translation paths).

**Translation files**: `i18n/translations/api/controllers.{locale}.yml` and `common.{locale}.yml` (4 locales: de, en,
fr, it). Path format: `api.controllers.agent.name` resolves to `controllers.{locale}.yml` → key `agent.name`.

**Controller usage**: Always use `ApiLocaleString.from_i18n_path()` for `name` and `description` class attributes. Add
translation keys for new controllers in all 4 locale files.

**Endpoint flow**: `I18nMiddleware` extracts locale from request headers (`lang`, `locale`, `Accept-Language`), query
params, or path params (default: `"de"`, whitelist: `["de", "en", "fr", "it"]`). Injected via `Depends(use_locale)` as
`t: LocaleHandler`. Pass to services and DTOs. DTOs with user-facing strings implement `in_locale(t)`.

## Authentication & Authorization

**Permission template**: `aihub.[user|admin].<resource>.{path_param}` — path parameters (`{agent_class}`, `{agent_id}`,
`{thread_id}`) are interpolated from the URL at request time.

**Wildcards**: in a *rule*, `*` matches one token and `>` one or more trailing tokens. In a *template*, `?*` asks "any
rule with one more token here" and `?>` asks "any rule at or below this node" — a rule naming exactly that node
(`aihub.user.knowledge.db_a` vs `aihub.user.knowledge.db_a.?>`) satisfies it.

**Controller integration**: `Security(self.user_with_permission("aihub.user.agent.{agent_class}.?>"))` handles auth +
permission validation + OpenTelemetry span enrichment (user ID, email, roles, resource context) automatically.

**Service-level checks**: `AccessChecker.from_user(user).has_access_to_agent(agent_class, agent_id)` for fine-grained
authorization beyond endpoint-level permissions.

**Thread access**: every thread and event endpoint decides through `ThreadAccess` (`routes/thread/thread_access.py`).
Members and sysadmins may read a thread; process access counts only for a thread that has a process. Only members post
into a thread. A member's scoped API token reaches a thread only when its scope covers every agent stored on it
(`ThreadDTO.stored_agents`, since `agents` leaves out agents whose configuration cannot be loaded) and every agent with
an event in it (`ThreadEntity.within_token_scope`, async because the event lookup runs in a worker thread); thread
listings apply the same rule. The response of a post (agent stream and JSON routes, chat completions) drops each event
whose agent lies outside the scope (`ChatService.event_within_token_scope`), since a delegated sub-agent shares the
run's display. A client may name a new thread itself (the OpenWebUI pipe derives the id from the chat), which
`ThreadService.get_or_create_thread_to_post_in` creates for the caller. Scheduled-run thread ids are keyed with
`AIHUB_CONFIG_ENCRYPTION_KEY` (`ThreadEntity.scheduled_thread_id`), so no client can compute one and claim it first.

**Knowledge figures in OpenWebUI** (`FileController.get_figure`, ADR
`2026_11_17_knowledge_figures_served_through_openwebui_session_proxy`): the pipe links each figure of a knowledge source
to `/hub-figures/<tenant>/<thread>/<bucket>/<key>` on OpenWebUI's host, which Traefik rewrites to
`/api/v1/<tenant>/files/figures/...`. The viewer comes from OpenWebUI's session cookie (`OpenWebuiSessionAuthHandler`),
not a bearer token, so the route is out of the OpenAPI schema and only answers requests OpenWebUI's own pages make: an
image tag or opening the image in a new tab (`Sec-Fetch-Site: same-origin`, `Sec-Fetch-Dest` `image` or `document`).
`FigureAccess` grants a figure when the viewer may view the thread (`ThreadAccess.can_view_entity`, which skips building
the thread DTO), the figure sits in its own document's figure folder inside a grounding node the thread's persisted
events hold, and the viewer may still use the agent that sent it. `FigureImage` bounds size and pixels, re-encodes, and
adds the response headers. Text in a source follows the same rule, which is why namespace access is deliberately not
checked.

**Access capability catalog**: `AccessController` (`routes/access/`, served at `/access/capabilities` &
`/access/presets`) builds the human-readable capability table shown in the role and tenant-ceiling editors (and
read-only on the user page). It introspects each controller's routes at runtime and derives each capability's access
rule from the route's own `user_with_permission` guard — the single source of truth, never restated. To surface an
endpoint in the catalog, annotate its **fluent builder method** with
`@access_catalog_entry(i18n_path="api.access.capabilities.ops.<key>")` (the decorator lives in `api/decorators/`;
label/description only — the rule is derived). A guard containing `?` (`?>`/`?*`) has no single satisfying rule, so its
capability is read-only. The service gate (`aihub.user.service.X`) is synthesized from `service_name`; "Administer"
appears when an `aihub.admin.service.X` endpoint exists. The permission-string grammar (prefixes +
`agent_/process_/service_{user,admin}_rule` builders) lives on `AccessChecker`, not restated here. A curated plane
(sysadmin-api) that can't build the catalog locally subclasses `AccessController` and overrides the endpoints to proxy
them to the main API.

**Tenant access matrix** (#2289): `AccessController.get_tenant_access_matrix` (`GET /access/tenant-matrix`,
sysadmin-only, proxied by sysadmin-api) shows the effective level (none/user/admin) of up to `MAX_MATRIX_TENANTS` (7)
active tenants on every resource: `tenant_ids` names them (unknown ids ignored, more than 7 is a 422), and without it
the first 7 by name are evaluated. The evaluator is linear in tenants and holds the GIL, hence the cap. The agent,
process and knowledge enumeration is shared with the catalogue through `AccessResourceEnumerator`; knowledge comes from
`KnowledgeService.get_database_names` (names and labels only, no per-folder document count).
`AccessMatrixResourceCatalog` builds the rows: service gates and their resource-wide capabilities, agent classes (admin
= the concrete class rule, user = anything beneath it), agent/process instances, knowledge databases (the admin rule
only, the grant view's "Manage": admin or none, never user) and namespaces, models (capped at user); process classes and
model capabilities are headers without cells. Rows nest like the grant view: every top-level row is a service section
(its gate row), followed by its resource-wide capabilities and then the family keyed by that service name (agent,
process, knowledge, model); a family whose service is not mounted stays top-level. `description`, `user_capability` and
`admin_capability` come from the same `@access_catalog_entry` labels and ops constants as the capability catalogue
(`SERVICE_USE_LABEL`, `AccessCapabilityService.model_note`). Each row lists `user_gates` (any one open grants use) and
an `admin_gate`: agent instance `agent`+`openai` (openai only for conversational agents), namespace `knowledge`+`file`,
model `openai` only, the rest their own service. Gates whose controller is not mounted are dropped.
`AccessMatrixEvaluator` (pure, takes any `{subject_id: AccessChecker}`, the building block for the per-user matrix
#2290): the admin gate open keeps the rule level; only a user gate open caps it at user; no gate open empties the cell
and names the closed gates. Not shown: the bot and OpenWebUI's own visibility/knowledge sync check resource rules
without any service gate, and agents read the folders their profile lists without one (knowledge tools narrow them to
what the asking user may read; RAG and namespace-selection profiles without `restrict_to_user_access` check no folder
rule), so a blocked folder cell means users cannot open it, not that no agent reads it. Do not add agent/openai gates to
folders. Ignores `Controller.additionally_required_permission` (no production mount sets it).

## Dynamic Endpoint Registration

The API doesn't hardcode agent or process endpoints. Discovery services dynamically register/deregister FastAPI routes
based on what's available on NATS.

**`AgentEndpointsDiscoveryService`**: Every `DISCOVERY_INTERVAL_SECONDS` (60), broadcasts `ClassDiscoveryRequestEvent`
via NATS. Online agents respond with metadata (start/stop/HITL event specs, config schema, form definition). The service
creates FastAPI endpoints for each agent class's events — both regular and streaming variants. When agents go offline,
their endpoints are removed and the OpenAPI schema is invalidated.

**`ProcessEndpointsDiscoveryService`**: Same pattern for processes. Registers form GET/POST endpoints for human input
steps and data POST endpoints for programmatic input.

**Online status counts completed rounds, not the clock** (#1970). The shared round lives in `EndpointsDiscoveryService`;
the subclasses only broadcast, name and register classes.

- **Rule**: a class is online while its `last_discovered` is at or after the *start* of the round
  `DISCOVERY_MISSED_ROUNDS_BEFORE_OFFLINE` (3) completed rounds back (`DiscoveryRoundEntity.online_threshold`). The
  start, not the end, because answers are stamped after the response wait.
- **What completes a round**: NATS connected before the broadcast and after the wait with no reconnect in between
  (`nc.stats["reconnects"]`), and all of it inside `DISCOVERY_ROUND_TIMEOUT_SECONDS`. Anything else is logged as an
  error and not recorded, so it moves no class towards offline. The NATS check matters because nats-py buffers a publish
  while reconnecting instead of raising. A class whose answer cannot be saved counts as not having answered
  (`_stamp_answer`); it does not fail the round for every other class.
- **Max silence**: the threshold is never older than `DISCOVERY_MAX_SILENCE_SECONDS`. Without it, a fault that fails
  every round, or the rounds left from before an API restart, would keep dead classes online indefinitely. Left empty
  (the default) it is 2.5× the longest the missed rounds can take, `MISSED × (INTERVAL + ROUND_TIMEOUT)`: 900 s with the
  defaults, and it follows the interval when that is raised. An explicit value must exceed that span.
- **Several API processes**: every gunicorn worker or replica runs rounds, because each registers the dynamic endpoints
  on its own app, but only the holder of the Redis `DiscoveryRecorderLease` (`discovery:{kind}:recorder`) records them.
  Rounds from N processes would make "the last N rounds" span a fraction of the configured time. While Redis is
  unreachable the lease reports not held, so rounds still reconcile endpoints and are simply not recorded.
- **One rule everywhere**: `is_online_since(threshold)`, the scheduler, `get_online_conversational` and endpoint removal
  all use it. Services read the threshold once per request and pass `is_online` into the DTO factories.
- **Cold start**: until that many rounds exist, the wall-clock window they would span stands in.
- **After the round**: the agent service's Langfuse/OpenWebUI syncs run in `_after_round`, outside the timeout. Last, on
  the lease holder and once the lifespan has connected the access hooks, `DefaultTenantAgentService.reconcile` creates
  each new tenant's default Universal Agent assistant and sweeps those of deleted tenants (ADR
  `2026_12_08_default_universal_agent_per_new_tenant`).

**`ModelCreationService`** + **`EventModelCreationService`**: Convert announced JSON schemas into Pydantic models at
runtime using `jambo.SchemaConverter.build()`. Agent input models are built from `EventSpecs.api_input_schema`, which
the event itself defines (`BaseEvent.api_input_model()`): no server-filled fields, and the shapes the event converts
itself, such as inline files. Output models exclude internal fields (`_event_name`, `_parent_event_names`). These models
power the dynamic endpoint request/response validation and OpenAPI documentation. Process endpoints
(`EventModelCreationService`) still strip their own list of fields.

**Events own their API input**: the dynamic agent endpoints pass the validated body to
`expected_type.from_api_payload(payload, event_name=…, event_parents=…, context=ApiPayloadContext(…))`. It resolves the
registered class (or its closest parent), validates against the real input model, runs the class's conversion hook (e.g.
`UserMessageEvent` stores inline `files` in the `agent-files` bucket via `InlineFile.store_all`) and fills in the caller
and locale. Never add field- or event-specific logic to the API for this; see ADR
`2026_10_30_events_own_their_api_input`.

**Request size**: `request_limits/BodySizeLimitMiddleware` refuses any request body over `API_REQUEST_MAX_BODY_BYTES`
(64 MB) while it arrives, whatever its content type: FastAPI reads the whole body of every endpoint that takes one, so a
JSON-only limit could be bypassed by sending another type or none. A form upload is a `multipart/form-data` request to a
route that parses a form (its `body_field` is a `Form`/`File`, which Starlette spools to disk) — the label alone is
caller-controlled, and a JSON route reads a multipart-labelled body whole. A form upload is left out unless its path is
in `form_upload_limits`. The My Files upload (`UserKnowledgeController.UPLOAD_PATH`) is bounded at
`ApiRequestLimitSettings.my_files_max_upload_bytes` (from `API_REQUEST_MY_FILES_MAX_UPLOAD_MB`, whole MB of 1,048,576
bytes, default 50) + `MULTIPART_OVERHEAD_BYTES` (64 KB for the boundary and part headers) and refused with 413 ("The
file is too large."): before the form is parsed when its declared length passes the bound, and while it is parsed once
the bytes received pass it. Both happen before auth, since FastAPI reads the form before it resolves dependencies.
`UserKnowledgeService._read_bounded` still checks the file. The web reads the same limit from
`FolderListingDTO.max_upload_bytes`. The paths passed as `exempt_path_suffixes` (the parsing upload, which streams and
bounds itself at 100 MB) are left out. It is registered first in `ApiRunner._get_api_app`, so CORS still wraps its 413.

**Response compression**: `GZipMiddleware` (level 6) compresses every response over 500 bytes for a client that accepts
gzip; the compose Traefik router does not compress API traffic. `/agents/instances` repeats class-level schemas in every
profile: 16 MB on staging, 2.3 MB gzipped. It sits inside `I18nMiddleware`, because that `BaseHTTPMiddleware` re-sends
every response as a stream, and gzip outside it would compress even the smallest one and drop its `Content-Length`. SSE
(`text/event-stream`), audio, images and archives are never compressed, and neither is `application/octet-stream`: file
downloads use it whatever they hold, mostly PDFs and Office files that are compressed already.

## Agent-API Communication

**API → Agents** (pub/sub): `ExternalAgentEventDistributor` publishes `StartEvent`/`HumanInTheLoopResponseEvent` to
agent NATS topics. Agents subscribe to thread-specific subjects.

**Agents → API** (pub/sub): Agents publish `DisplayEvent`s. The API has two parallel NATS subscribers: `EventPersister`
stores ALL events to MongoDB (audit trail). `WebSocketSender` broadcasts display events to connected WebSocket clients
in real-time, wrapped in `ContextualizedAgentEvent` (adds agent_class, thread_id, locale context).

**DisplayEvents union** (`sockets/events/server_to_user/contextualized_agent_event.py`): The `DisplayEvents` type alias
is a discriminated union of all event types the WebSocket can serialize. The `event_discriminator` function walks
`_parent_event_names` to find the closest match in the union. **When adding a new subclass of any event type already in
the union, you MUST add the subclass to the `DisplayEvents` union too** — otherwise it silently downcasts to the parent
class during serialization, and the frontend echoes back the wrong type. See PR #1031 for the bug this caused with HITL
subtypes.

**Agents → API** (RPC): `AgentConfigResponder` and `ProcessConfigResponder` serve configuration data via NATS
request-reply on `aihub.rpc.config.agent.*.*` / `aihub.rpc.config.process.*.*`. Agents fetch their config at runtime
without needing it baked into event payloads.

**Protocol conversion**: WebSocket sends `ContextualizedAgentEvent` JSON. OpenAI-compatible SSE streams
`ChatCompletionChunk`. Aggregated endpoint collects events into `ChatCompletion` response.

## WebSocket

- Endpoint: `/api/v1/{tenant_id}/events/ws` (in `EventController`)
- Auth: First message must contain `{"token": "Bearer ..."}` — validated against auth handler
- Read-only from client: inbound messages after auth are ignored (security)
- Multi-connection per user: `WebSocketManager` tracks connections per user ID, syncs across tabs/devices
- Event routing: `WebSocketSender` finds thread participants via `ThreadEntity`, broadcasts to all their connections
- Token scope: a scoped token without `aihub.user.service.event` is closed with `4003`; a scoped connection only gets an
  event when its emitting agent and every agent stored on or speaking in its thread lie within its scope. The sender
  looks the speakers up (`WebSocketSender.thread_agents`, cached 60 s) only while a member has a connection whose scope
  leaves out some agent (`WebSocketManager.has_scoped_connection`); without them a scoped connection gets nothing

## Lifetime Manager

`runners/lifetime/lifetime_manager.py` — FastAPI lifespan context manager wiring all infrastructure at startup.

**Startup order**: MongoDB → agent-secret key guard → Redis/Milvus/S3 → NATS + JetStream → event persistence subscribers
→ WebSocket infrastructure → event distributors → RPC responders → discovery services → DB initialization (default
roles, knowledge buckets) → cron scheduler → Langfuse provisioning.

All resources stored in `app.state`, accessible via the dependencies listed above.

**Agent-config secrets** (#1587, ADR `2026_11_02_agent_config_secrets_decrypted_at_validation`): `ConfigSecrets`
(`util/config_secrets.py`) encrypts secret fields on create and update and masks them in
`FullAgentInstanceDTO.from_class_and_config`, the single choke point every response holding a profile goes through. The
RPC `get_agent_configuration` stays unmasked, because the agent decrypts the ciphertext itself. The key is needed only
when a non-empty string sits at a secret path. `ConfigSecrets.ensure_key_for_stored_secrets()` runs right after the
Mongo connection and refuses to start the API when such a value is stored and the key is unset or malformed. It is
permanent, not a transitional migration: it keeps masking from raising at runtime, which would make discovery drop the
profile and the OpenWebUI sync delete its model.

**One event loop**: MongoEngine is synchronous, so DB calls inside `async def` handlers stall HTTP, WebSocket and NATS
callbacks. Entities already ported to Beanie (`BeanieInitializer.DOCUMENT_MODELS`, initialised in the lifespan next to
MongoEngine) are awaited instead, which is how `AgentService.get_agent_configuration` serves the config RPC. Discovery
rounds still wrap their MongoEngine reads in `asyncio.to_thread`; do the same in any new hot path that reads a
MongoEngine entity. See `packages/core/swiss_ai_hub/core/persistence/README.md`. `ensure_active_tenant` takes
`app.state.redis` so concurrent first requests do not write `active_tenant_id` to Keycloak several times.

**`CronScheduler`**: Fires cron-scheduled agent runs. Lives in `swiss_ai_hub.core.scheduling` and is only *wired* here —
it takes no FastAPI objects and registers no routes, so the move into `aihub-daemon` (#1203) is the dozen lines in
`lifetime_manager.py`, not a port. Correct across N replicas via a Redis leader lease; all its state (leadership, tick
watermark, per-occurrence claims, retention window) is in Redis and nowhere else. Tuned entirely through
`SchedulerSettings` (`SCHEDULER_*`), including `SCHEDULER_EVENT_RETENTION_DAYS`, which is **0 (off)** by default —
pruning a tenant's run history has to be switched on, never started by a deploy. Started *after*
`initialize_startup_tenant()` so a first tick cannot outrun tenant and role setup, and after
`move_profile_crons_to_schedules()`, the transitional migration that turned each profile's old `cron` field into a
system schedule. Its reads (schedulable classes, active schedules, their profiles) are awaited from Beanie, because this
process also serves every HTTP and WebSocket request.

**Schedules** (#2655, ADR `2026_12_11_schedules_as_platform_resource`) are `ScheduleEntity` records managed by
`ScheduleController` (`routes/schedule/`, tenant-scoped `/schedules`). Every route needs `aihub.user.service.schedule`
(the personal-schedule rule; the admin rule implies it, and so does `aihub.user.>`, so the default `AIHubUser` role
grants personal schedules) and `ScheduleAccess` decides per schedule: a system schedule needs
`aihub.admin.service.schedule` plus admin access to its target profile; a personal one (#2656, ADR
`2026_12_14_personal_schedules_run_in_the_owners_name`) is changed and resumed only by its owner, while a schedule admin
may see, pause and delete it. Another tenant's schedule, and another user's personal one for a non-admin, is a 404.
Personal schedules are saved only if the caller, without the sysadmin bypass, passes
`ScheduleOwnerResolver.block_reason`. They have no scope of their own until #2779 brings one back: a request sending
`scope` is a 422, and the ADR's §5 lists what that takes. A schedule a scoped API token saves keeps the token's scope
(`ScheduleEntity.token_scope`, ADR `2026_12_15_token_scope_travels_into_agent_runs`). Create, resume and every cron
change move `effective_since` to now, so missed runs never fire. The thread id is set by the server only
(`ThreadEntity.schedule_thread_id`), never returned, and the request DTOs forbid unknown fields: retention prunes
exactly these threads. Deleting a profile deletes its schedules in every tenant; deleting a tenant (sysadmin-api)
deletes the tenant's schedules.

A schedule's cost is checked when it is **saved or resumed**, not metered while it runs: `ScheduleService` calls
`ScheduleAdmission`, which computes how many runs the expression declares and rejects it with a 400 if it passes
`SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH` (default every-minute, so it refuses nothing expressible) or
`SCHEDULER_MAX_TOTAL_RUNS_PER_MONTH` across all active schedules (default off). A personal schedule is also counted with
its owner's other active personal schedules in the tenant against `SCHEDULER_MAX_RUNS_PER_OWNER_PER_MONTH` (default
1500, 0 disables it). No ceiling counts a blocked schedule (its `blocked_reason` set); an owner's save or resume clears
the reason once the owner check passes, and is then checked against the ceilings. This bounds how *often* an agent
starts, not what it spends — that is #1766/#1767/#1452/#441. See ADR `2026_08_11_cron_scheduled_agent_runs` §9 for why
runtime metering was implemented and withdrawn.

## Testing

**Location**: `playground/testing/tests/<domain>/test_*.py`

**Three test types**:

1. **API tests** (`test_*_api.py`): HTTP-level with `AsyncClient` + `ASGITransport`. Use `ApiTestRunner` or
   `SimulatedAgentApiTestRunner`.
2. **Service unit tests** (`test_*_service_unit_tests.py`): Mocked NATS/DB via `patch.object` on entities.
3. **Integration tests** (`test_*_api_with_custom_event.py`): Full flow with `SimulatedAgentApiTestRunner` — simulates
   agent discovery responses and event handling over real NATS.

**Key classes**: `ApiTestRunner` (sync tests), `SimulatedAgentApiTestRunner` (async, simulates agents via NATS —
`.with_simple_chunk_events()`, `.create_agent_config_in_db()`, auto-responds to discovery requests).

**Auth bypass**: `TestAuthHandler` from `swiss_ai_hub.core.testing.auth_utils`. Returns the fixed test identity defined
in `core/testing/auth_utils/test_identity.py` (`TEST_USER_OID`, `TEST_USER_EMAIL`, `TEST_USER_ROLES`) and bypasses token
parsing. Lives under `core.testing` — not `core.auth` — so it is not reachable from production code.

**Interactive testing**: `cd playground/testing && python main.py` → http://localhost:8000 (frontend),
http://localhost:8000/api/v1/active/docs (Swagger).

**Pagination**: `PageNumber` and `PageSize` types in `pagination/`. Services return `tuple[int, list[DTO]]`.

## New Endpoint Workflow

1. Create DTOs in `routes/my_domain/dto/` (Pydantic v2, `from_entity()` factory, `in_locale(t)` if localized)
2. Create Service in `routes/my_domain/my_service.py` (`@staticmethod` + `@trace_fn`, call entities for persistence)
3. Create Controller in `routes/my_domain/my_controller.py` (extend `Controller`, set `name`/`description` via
   `ApiLocaleString.from_i18n_path()`, `icon`, fluent methods returning `Self`)
4. Add translations in `i18n/translations/api/controllers.{de,en,fr,it}.yml`
5. Register in `app/main.py`: `runner.mount(MyController(auth=auth).method_a().method_b())`
6. Write tests in `playground/testing/tests/my_domain/`
7. Run `make test`

## Essential Files

- Production entry: `packages/api/app/main.py`
- Controller base class: `packages/core/swiss_ai_hub/core/routes/controller.py`
- Example controller: `packages/api/swiss_ai_hub/api/routes/agent/agent_controller.py`
- Example service: `packages/api/swiss_ai_hub/api/routes/agent/agent_service.py`
- Lifetime manager: `packages/api/swiss_ai_hub/api/runners/lifetime/lifetime_manager.py`
- Agent discovery: `packages/api/swiss_ai_hub/api/services/agent_endpoints_discovery_service.py`
- Model creation: `packages/api/swiss_ai_hub/api/services/model_creation_service.py`
- Event models: `packages/api/swiss_ai_hub/api/events/event_model_creation_service.py`
- RPC responders: `packages/api/swiss_ai_hub/api/rpc/agent_config_responder.py`
- WebSocket manager: `packages/api/swiss_ai_hub/api/sockets/manager/web_socket_manager.py`
- DisplayEvents union: `packages/api/swiss_ai_hub/api/sockets/events/server_to_user/contextualized_agent_event.py`
- i18n: `packages/api/swiss_ai_hub/api/i18n/api_locale_string.py`, `api_locale_handler.py`
- Test runner: `packages/api/swiss_ai_hub/api/runners/simulation/agent/simulated_agent_api_test_runner.py`
- Playground: `packages/api/playground/testing/main.py`
