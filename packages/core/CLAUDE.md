# packages/core - Foundational Shared Library

**Purpose**: Shared infrastructure library used by ALL Swiss AI Hub services. Code belongs here if used by 2+ services.
Three major systems: event-driven architecture (Swiss AI Agent Protocol), authentication/authorization, and AI/ML
utilities. NOT for service-specific business logic — that belongs in `packages/agent`, `packages/process`,
`packages/pipeline`, etc.

## Folder Structure

```
packages/core/swiss_ai_hub/core/
├── agents/                          # Agent config base + workflow visualization
│   ├── agent_config.py               # Base config class (Form duality pattern)
│   ├── agent_ref.py                  # Agent instance reference
│   └── visualizers/types/           # Workflow graph types (NodeData, EdgeData, WorkflowGraph)
├── auth/                            # Authentication & authorization
│   ├── access/access_checker.py      # Permission matching engine (hierarchical wildcards)
│   ├── dependencies/                # Auth handlers (AuthHandler → OAuth2, Token, Bearer, OpenWebUI, DevOnly)
│   └── identity/                    # Identity models (UserIdentity, TenantIdentity)
├── context/                         # Context utilities
├── dependencies/                    # NATS client dependency injection (use_nats)
├── discovery/                       # DiscoverySettings (DISCOVERY_*) + DiscoveryKind for the API's class discovery rounds
├── dispatcher/                      # Workflow orchestration
│   ├── base_dispatcher.py            # Abstract: event routing, step execution, state management
│   └── stores/                      # JetStreamEventStore (event replay), StepStore (Redis)
├── displayers/                      # Real-time event emission for UI streaming
│   ├── event_displayer.py            # Core: display_chunk(), display_thought(), display_llm_stream()
│   ├── stream/stream_processor.py    # Buffers output by ContentType (REGULAR/THINKING)
│   ├── parser/tag_parser.py          # Parses <think>...</think> tags from LLM output
│   └── buffer/stream_buffer.py       # Auto-flush on sentence boundaries or size thresholds
├── distributor/                     # External event distributors (agent + process)
├── exceptions/                      # HTTP-boundary exception handlers (ModelGatewayErrorHandler)
├── events/                          # Event type hierarchy (~100 event types)
│   ├── base_event.py                 # Root: auto-registry, polymorphic deserialization, API input
│   ├── api_payload_context.py        # What an event may need to convert API input (user, agent, S3)
│   ├── utils.py                     # Event utility functions
│   ├── discovery/                   # Shared discovery (ClassDiscoveryRequestEvent, EventSpecs incl. api_input_schema)
│   ├── agent/                       # Agent-scoped events
│   │   ├── control_and_display_event.py
│   │   ├── aitl/                    # Agent-in-the-loop delegation events
│   │   ├── bitl/                    # Bot-in-the-loop integration events
│   │   ├── common/                  # Common agent events (LimitChatHistory, StandaloneQuestionCondenser)
│   │   ├── control/                 # ControlEvent, StartEvent, StopEvent, ExceptionEvent
│   │   ├── cost/                    # CostEvent, LLMCostEvent
│   │   ├── discovery/               # Agent discovery events
│   │   ├── display/                 # DisplayEvent, ChunkEvent, ThoughtEvent
│   │   ├── guard/                   # Guard acceptance/rejection events
│   │   ├── hitl/                    # Human-in-the-loop request/response events
│   │   ├── memory/                  # Memory operation events (retrieve, store, history)
│   │   ├── router/                  # LLM routing events
│   │   ├── semantic/                # SemanticEvent + OpenInference tracing subtypes
│   │   └── user/                    # UserMessageEvent, UserUploadedFile, InlineFile (+ settings)
│   ├── process/                     # Process-scoped events
│   │   ├── process_event.py          # Process orchestration base
│   │   ├── start/, stop/, exception/ # Process lifecycle events
│   │   ├── work/                    # WorkEvent: Agent, Human, Process, Program
│   │   ├── work_request/            # WorkRequestEvent: Agent, Human, Program
│   │   └── discovery/               # Process discovery events
│   └── pipeline/                    # Pipeline events (SourceUpdatedEvent)
├── form/                            # Form system (Form duality, FormkitElement, PrimeVueElement, 31 elements)
│   ├── form.py                      # Form base class with duality pattern
│   ├── config_specs.py              # ConfigSpecs: announced JSON schema of a Form (agents, processes, ingestors)
│   ├── secret_field_walker.py       # SecretFieldWalker: dotted paths of Password/SecretFileInput fields in an announced form
│   ├── base/                        # FormkitElement, PrimeVueElement bases
│   └── elements/                    # 31 concrete form elements
├── generative_ai/                   # AI/ML utilities
│   ├── chat_history/                # Chat history management + memory extension + input-size guard
│   ├── document/                    # Loaders (MinerU, MarkItDown, Eml, DocumentIntelligence), extraction,
│   │                                #   parsers, refinement
│   ├── evaluation/                  # LLM evaluation
│   ├── guards/                      # Guard implementations (PII, context, confidence, few-shot)
│   ├── knowledge_documents/         # KnowledgeDocumentReader: list, path-filter and load ingested documents;
│   │                                #   KnowledgeContentSearch: exact and regex search over their parsed text
│   ├── structured_extraction/       # RecordSchemaBuilder + RecordExtractor: runtime-schema record extraction
│   ├── memory/                      # AgentMemory (user + org scoped via mem0; per-agent extraction model)
│   ├── processors/                  # Post-processors (ParentSummary, PrevNext, ScoreScaler)
│   ├── prompting/                   # Few-shot examples, language detection
│   ├── rerank/                      # Reranking via LiteLLM (provider-agnostic)
│   ├── resources/                   # LLMConfig, EmbeddingModelConfig, RerankingModelConfig
│   ├── retrieval/                   # RAG: retrieve_nodes, condense_question, combine_nodes
│   ├── retrievers/                  # KnowledgeRetriever (Milvus), BaseRetriever
│   ├── routing/                     # LLM-based event routing
│   └── utils/                       # Shared AI utilities
├── ingestors/                       # Ingestor config base (Form duality), the pipeline counterpart of AgentConfig
│   └── ingestor_config.py            # IngestorConfig: identity fields a knowledge database is created with
├── source_pipelines/                # Source pipeline config base (Stage 1: external system → data lake)
│   └── source_pipeline_config.py     # SourcePipelineConfig: no identity fields; secret_field_paths() from secret elements
├── infrastructure/encryption/       # ConfigEncryptionSettings: AIHUB_CONFIG_ENCRYPTION_KEY (Fernet), shared by API + runtimes; also keys scheduled-run thread ids
├── secrets/                         # Secret configuration fields: encrypted at rest, masked in responses
│   ├── secret_encryption_service.py  # SecretEncryptionService: enc:v1: ciphertext, masks carrying an identity handle, submitted ciphertext refused, fail-closed
│   ├── secret_path_transformer.py    # SecretPathTransformer: apply a transform at dotted paths, fans out over repeaters
│   └── secret_redactor.py            # SecretRedactor: a run's decrypted secret values out of spans and logs (whole value below 8 chars)
├── i18n/                            # Internationalization
│   ├── locale_string.py              # Multi-language container (de, en, fr, it)
│   ├── locale_handler.py             # Runtime locale resolution with fallback chains
│   └── translations/                # YAML files: {scope}/{name}.{locale}.yml
├── imap/                            # Mail config + MIME parsing (MailParser, ParsedMessage, ImapClientConfig)
├── jira/                            # Read-only Jira for agents: JiraConnectionConfig, JiraTicketSearch, JiraHtml and JiraTimestamp (shared with the pipeline)
├── mcp/                             # MCP client configuration (McpClientConfig StepConfig, McpSettings allow-list)
├── network/                         # PublicHostGuard: refuses admin-set URLs that point inside the platform (SSRF)
├── infrastructure/                  # External service settings (Pydantic BaseSettings)
│   ├── api/                         # AIHubSettings (buckets, CORS, OpenAI endpoint)
│   ├── nats/                        # NatsSettings (broker connection)
│   ├── mongo/                       # MongoSettings (FerretDB connection)
│   ├── redis/                       # RedisSettings (Valkey connection)
│   ├── milvus/                      # MilvusSettings (vector DB)
│   ├── s3/                          # S3StorageSettings (SeaweedFS)
│   ├── langfuse/                    # LangfuseSettings + LangfuseProvisioner
│   ├── litellm/                     # LiteLLMProxySettings + LiteLLMService (user key) + LiteLLMCustomerService (acting tenant as LiteLLM customer, ADR 2026_11_09) + LiteLLMUserReconciler / LiteLLMUserAdminService (users and keys follow Keycloak, ADR 2026_11_12)
│   ├── opentelemetry/               # SmartTracer + trace_fn decorator
│   ├── logging/                     # Logging setup (enable_logging())
│   ├── mineru/                      # MineruSettings (document parsing)
│   ├── rclone/                      # RcloneSettings (cloud sync)
│   ├── mem0/                        # Long-term memory settings
│   ├── sharepoint/                  # SharePointSettings
│   └── azure_*/                     # Azure Cognitive Services, Data Lake
├── persistence/                     # Database abstractions (MongoEngine ODM)
│   ├── access/                      # RoleEntity, TenantMetadataEntity, UserTenantRoleEntity
│   ├── agents/                      # AgentConfigEntity
│   ├── discovery/                   # DiscoveryRoundEntity: completed rounds that online status is judged against
│   ├── process/                     # ProcessConfigEntity
│   ├── messaging/                   # ThreadEntity, PersistedAgentEventEntity, PersistedProcessEventEntity
│   ├── user/                        # UserDashboardEntity (user dashboard config)
│   ├── form/                        # ConfigSpecsEntity (announced schema, stored as a JSON string)
│   ├── i18n/                        # LocaleStringEntity
│   ├── rag/                         # RAG document persistence (BucketEntity, IngestorEntity, SourcePipelineEntity, NamespaceEntity, …)
│   ├── notification/                # NotificationEntity
│   └── scheduling/                  # ScheduleEntity: one cron schedule aimed at one agent profile (#2655), system or personal (#2656)
├── polling/                         # JSPoller (JetStream batch consumption)
├── processes/                       # Process config base (process_config.py)
├── publishers/                      # JSPublisher (JetStream, durable) + NCPublisher (NATS Core, ephemeral) + SourceUpdatedPublisher (data lake changed → owning ingestor)
├── records/                         # Record types
├── requester/                       # RPC request side (AbstractRequester, NCRequester)
├── responder/                       # RPC response side (AbstractResponder, NCResponder)
├── routes/                          # FastAPI base controllers
│   ├── controller.py                # Abstract: base_route, auth DI, permission templates, OTEL spans
│   └── health/                      # HealthController, HealthServer, health checks
├── rpc/                             # AgentConfigClient, ProcessConfigClient (request-reply)
├── runners/                         # Execution runners
├── scheduling/                      # Cron-scheduled agent runs: CronScheduler fires active ScheduleEntity records (claims per schedule, effective_since floor; personal ones as a UserMessageEvent in the owner's name after a per-tick ScheduleOwnerResolver rebuilds the owner once per tick, puts the schedule's stored `token_scope` on it and checks each schedule's agent), CronSchedule, calculator, admission, Redis state, settings
├── settings/                        # App-level configuration (EnvironmentSettings)
├── streams/                         # StreamManager (JetStream stream lifecycle)
├── subscribers/                     # JSSubscriber + NCSubscriber + agent/process specializations
├── testing/                         # Testing utilities
│   ├── asyncio_utils/bdd.py         # @async_test decorator for async pytest-bdd
│   ├── auth_utils/                  # fake_user(), user_mocks, role_mocks, OAuth2 test utils
│   └── route_adapter/asgi_adapter.py # ASGI adapter for testing FastAPI routes
├── topic_managers/                  # Subject string builders (Agent, Process, Pipeline)
├── topics/                          # NATS subject structures (auto-registry, polymorphic parsing)
├── tracing/                         # NATSMessageHeaders (OTEL trace context propagation)
└── workflow/                        # Dispatchable workflow system
    ├── dispatchable_workflow.py      # Base class for agents/processes (@step annotations)
    └── annotations/                 # Step annotation extractors
```

## Import Convention

Two rules govern imports, depending on where the import happens:

**Within `packages/core`** — always use fully qualified direct paths to the source file:

```python
from swiss_ai_hub.core.events.agent.control.start.start_event import StartEvent
from swiss_ai_hub.core.events.process.work.agent.agent_work_event import AgentWorkEvent
from swiss_ai_hub.core.form.form import Form
from swiss_ai_hub.core.publishers.js_publisher import JSPublisher
```

**From other packages** (`packages/agent`, `packages/api`, etc.) — always import through `__init__.py` public interface:

```python
from swiss_ai_hub.core.events.agent import StartEvent, ChunkEvent
from swiss_ai_hub.core.events.process import WorkEvent, ProcessStartEvent
from swiss_ai_hub.core.publishers import JSPublisher
```

Each top-level directory has a lazy `__init__.py` with `TYPE_CHECKING` + `__getattr__` that provides the public
interface without eager loading.

## Event System (CRITICAL)

The heart of swiss_ai_hub.core. All inter-service communication uses events from this hierarchy. Understanding Control
vs Display separation is essential for working with any service.

### Auto-Registration

Events, Forms, and Topics all use `__pydantic_init_subclass__` to auto-register in class-level registries:

- `BaseEvent._event_registry` — enables `BaseEvent.deserialize_event(data)` for polymorphic deserialization
- `Form._form_registry` — enables form lookup by name
- `Topic._topic_registry` — enables `Topic.from_subject(subject)` for subject parsing

**Important**: Event sub-package `__init__.py` files MUST NOT eagerly import event classes. Eager barrel imports cause
duplicate registration errors via `__pydantic_init_subclass__`. Use the lazy `__getattr__` pattern instead.

### Event Hierarchy

```
BaseEvent (root — auto-registry, sequence numbering, trace dict)  [events/base_event.py]
│
├── ControlEvent (drives workflow execution)                       [events/agent/control/]
│   └── ProcessEvent (process orchestration)                       [events/process/]
│       ├── WorkEvent (signals work completion)                    [events/process/work/]
│       │   ├── AgentWorkEvent[TEvent: StopEvent]
│       │   ├── HumanWorkEvent
│       │   ├── ProgramWorkEvent
│       │   └── ProcessWorkEvent
│       └── WorkRequestEvent (delegates work)                      [events/process/work_request/]
│           ├── AgentWorkRequestEvent
│           ├── HumanWorkRequestEvent
│           └── ProgramWorkRequestEvent
│
├── DisplayEvent (UI/monitoring ONLY)                              [events/agent/display/]
│   ├── ChunkEvent (streaming LLM output)
│   └── ThoughtEvent (reasoning transparency)
│
├── ControlAndDisplayEvent (dual purpose)                          [events/agent/control_and_display_event.py]
│   ├── StartEvent, StopEvent (workflow lifecycle)                 [events/agent/control/]
│   ├── HumanInTheLoopRequest/Response (HITL)                     [events/agent/hitl/]
│   │   ├── Input, Confirmation, Chat requests (popup, yes/no, next chat message answers)
│   │   └── QuestionsRequest (a Chat request + ≤6 HumanInTheLoopChoiceQuestion: OpenWebUI's dialog, else `question` as text)
│   ├── AgentInTheLoopRequest/Response (AITL)                     [events/agent/aitl/]
│   ├── BotInTheLoopRequest/Response (BITL)                       [events/agent/bitl/]
│   ├── SemanticEvent (OpenInference tracing)                     [events/agent/semantic/]
│   │   ├── LLMEvent, RetrieverEvent, EmbeddingEvent
│   │   ├── RerankerEvent, ToolEvent, ChainEvent
│   │   ├── GuardEvent, AgentEvent
│   │   └── ExceptionEvent
│   ├── MetaQuestionDetectedEvent / NotAMetaQuestionEvent (meta-question gate) [events/agent/self_awareness/]
│   └── Capability and tool-loop calls (Contextualize/Compose/Complete Conversation, RecallMemory,
│       SearchKnowledge, ReadAttachedFiles, ExtractRecords and their results, RunToolLoop, ToolCallsDecided,
│       ToolCallApproved, ToolLoopIteration, ToolLoopFinished, MemoryStorageRequested)
│
├── UserMessageEvent (chat-UI contract — DO NOT subclass for domain data) [events/agent/user/]
├── CostEvent / LLMCostEvent (billing)                            [events/agent/cost/]
└── Discovery events                                               [events/agent/discovery/, events/process/discovery/]
```

### Events Own Their API Input

What an API caller sends for an event is defined by the event, not by the API (ADR
`2026_10_30_events_own_their_api_input`):

- `BaseEvent.api_input_model()` is the event without `_api_server_fields` (ids, timestamps, `user`, `locale`, display
  fields, `agent_config`). Agents announce its schema as `EventSpecs.api_input_schema`, and the API builds the endpoint
  body from it.
- A field the caller sends in another shape is overridden in `api_input_field_overrides()` and converted back in
  `_api_input_to_event_data()`. `UserMessageEvent` and `RAGStartEvent` accept `files` as `UserUploadedFile | InlineFile`
  and store the inline ones with `InlineFile.store_all`, which checks every file before storing any.
- `from_api_payload()` resolves the registered class for the event name (falling back to the closest parent, so
  agent-only subclasses inherit the conversion), validates the whole payload, converts it, and adds `_api_server_data()`
  (`StartEvent`: the caller and locale).
- Images inside messages go the same way: `ApiAttachments.event_data` checks and stores them with `StoredImage`
  (content-addressed under `agent-files/{class}/{id}/images/`) and leaves an `s3://agent-files/…` reference in the
  `ImageBlock`. `ResilientOpenAILike` signs such references just before every chat call (`StoredImageSigner`), so no
  agent handles them, and the API serves them to the UI from `…/instances/{id}/images/{name}`.
- Never put bytes in an event: NATS refuses messages over 1 MB (2 MB in production) and every event is persisted. Store
  them and carry a reference.

### Event Directory Scoping

Events are organized by which system they belong to:

| Scope                 | Directory                      | What belongs here                                                                   |
| --------------------- | ------------------------------ | ----------------------------------------------------------------------------------- |
| Agent events          | `events/agent/`                | All agent workflow events (control, display, HITL, etc.)                            |
| Process events        | `events/process/`              | Process orchestration, work delegation, process discovery                           |
| Pipeline events       | `events/pipeline/`             | Data pipeline events (SourceUpdatedEvent)                                           |
| Self-awareness events | `events/agent/self_awareness/` | Meta-question detection gate (`MetaQuestionDetectedEvent`, `NotAMetaQuestionEvent`) |
| Shared base classes   | `events/`                      | BaseEvent, shared discovery (ClassDiscoveryRequestEvent)                            |

### Creating a New Event

1. Choose the correct base class from the hierarchy above. An event that is part of the protocol — a call between steps
   or capabilities that an admin reading a run would want to see — is a `ControlAndDisplayEvent`, because the event
   history lists display events only. Plain `ControlEvent` is for internal bookkeeping no reader needs. Give it
   `_display_name`/`_display_description` from `lib.events.*` (the description is a short progress phrase: chat clients
   show it as a live status), a component in `packages/web/components/Event/Display/`, and an entry in the
   `DisplayEvents` union
2. Place in `events/agent/`, `events/process/`, or `events/pipeline/` based on scope
3. Auto-registers on import — no manual registration needed
4. Do NOT add eager imports to any `__init__.py` — this causes duplicate registration errors
5. If the event subclasses any type already in the `DisplayEvents` union
   (`packages/api/.../contextualized_agent_event.py`), add the new subclass to the union too — otherwise it silently
   downcasts during WebSocket serialization (see `packages/api/CLAUDE.md` → DisplayEvents union)

## Form System (Form Duality Pattern)

Located at `core/form/` (not under events — forms are independent of the event system).

The Form system enables a single Pydantic model to serve two purposes:

**Form mode** (rendering): Field values are `FormkitElement` instances. Call `to_formkit_form()` to extract a list of
form elements for the frontend (FormKit + PrimeVue rendering).

**Data mode** (submission): Field values are plain Python types. Standard Pydantic validation applies.

The duality is achieved through union types:

```python
class MyConfig(Form):
    name: Annotated[str | InputText, Field(description="Agent name")]
    model: Annotated[str | ModelSelect, Field(description="LLM model")]
    enabled: Annotated[bool | Checkbox, Field(description="Enable feature")]
```

### Key Form Methods

- `to_formkit_form()` — extracts FormkitElement instances, auto-assigns IDs, wraps nested Forms in Groups
- `to_form_submission_model()` — creates Pydantic model with FormkitElement types stripped from unions
- `to_configurable_submission_model()` — instance-based, includes only fields with FormkitElement values
- `deep_merge()` — merges non-configurable base values with form submission data
- `get_configurable_fields()` / `get_non_configurable_fields()` — separates editable from fixed fields

### Element Hierarchy

`FormkitElement` → `PrimeVueElement` → 31 concrete elements:

InputText, Textarea, InputNumber, InputMask, Password, InputOtp, Checkbox, ToggleSwitch, ToggleButton, RadioButton,
Select, MultiSelect, Listbox, CascadeSelect, SelectButton, DatePicker, ColorPicker, Rating, Knob, Slider, Group (nested
forms), Repeater (arrays), LocaleInput (multi-language), AgentSelector, ModelSelect, KnowledgeDatabaseSelector,
VectorStoreInput, IconSelector, SecretFileInput (a secret picked as a file, submitted as its text),
ModelBoundInputNumber and ModelGatedCheckbox.

**Model-bound elements**:

- **What they do**: `ModelBoundInputNumber` takes its maximum (`max_from`) and its default hint (`default_from`) from
  the LiteLLM `model_info` of the model picked elsewhere on the form. `ModelGatedCheckbox` can only be switched on while
  that model does not set `requires` to false.
- **How the model is referenced**: `model_ref` is written relative to the declaring form, with `../` for a parent.
  `FormkitElement.anchored_at`, called from `_prepare_formkit_element`, rewrites it to the path from the form root.
- **Where they are enforced**: the frontend applies them, and `ModelLimitValidator` in `packages/api` enforces them at
  save time, since the JSON schema cannot carry a bound that depends on another field.
- **Where they are used**: `LLMParameter` (temperature, top_p, accept_images) and
  `ConversationFields.number_of_input_tokens`.
- **Own override instead of the generic toggle**: a nullable `ModelBoundInputNumber` with an `override_label` reports
  `renders_own_unset_state()`, so `_prepare_formkit_element` does not mark it `nullable` and the frontend renders no
  "Enable X" toggle. The component shows its own checkbox with the model's default (or `fallback_default`, or "provider
  default") in the label, keeps the input visible but disabled while unset, and pre-fills the default when ticked. A
  budget without a `default_from` (the input tokens) shows `fill_factor` of its `max_from` limit as what applies, and
  that share is also its bound (`maximum_for`), used by the form, the API and the startup migration alike.

**Model requirements**: `ModelSelect.requirements` (`ModelRequirements` in `infrastructure/litellm/`) names the
capabilities (`ModelCapability`, each mapped to a LiteLLM `supports_*` flag) and the hosting locations
(`HostingLocation`) a picker's model must have. The picker sends them to `GET /models/mode/{mode}`, and
`ModelLimitValidator` refuses a save on a model that fails them or sets `aihub_general_purpose: false`. Unlike
`ModelGatedCheckbox`, a flag counts only when it is true, and a missing or unknown location fails. `unmet_by` and
`admits` take a plain `model_info` mapping so core stays independent of the API. Configs pass them through
`LLMConfig.as_form(requirements=...)` and, for conversational agents,
`conversation_form_elements(llm_requirements=...)`, which applies them to `llm` only. See ADR
`2026_11_04_capability_and_location_aware_model_selection`.

### Nested Forms

- Nested `Form` fields → automatically wrapped in `Group` elements with conditional visibility
- `list[Form]` fields → automatically wrapped in `Repeater` elements with a template item
- A `Group`'s `label` comes from the field's `title`, falling back to a short `description`. Only **nullable** groups
  get `help`, and only when a `title` supplied the label — otherwise the label already is the description and it would
  render twice. Their generated "Enable X" checkbox is the sole place a group's help is rendered, so a non-nullable
  group is left without it rather than shipping data no surface reads.
- A `Repeater`'s `help` comes from the item form's `repeater_help` `ClassVar` (a `LocaleString`, built with
  `AgentLocaleString` for agent-scope translations), shown under the list's title. Not from the field's `description`,
  which is English only and stays in the JSON schema.
- A nested `Form` that renders no elements (i.e. it was instantiated in data mode) is skipped entirely, unless it is
  nullable — a nullable group is still worth emitting for its enable toggle, but a non-nullable one would render as an
  empty fieldset. This is how `LLMConfig.as_form(include_default_parameter=False)` drops the parameter group.
- A nested element's pre-filled `value` comes from the **parent field's default instance** first (e.g.
  `knowledge: KnowledgeConfig = KnowledgeConfig()` whose `reranking_model` names `reranker/bge`), then from the leaf
  field's own class default. The UI falls back to these values for keys a stored profile lacks, so a profile saved
  before a sub-form existed opens with the declared model instead of an empty select. `default_factory` values are not
  inherited — they come from deployment settings at build time, and the admin picks them (e.g. the org-memory tenant).

## NATS Messaging

### Topics

Structured NATS subject representations with auto-registry and polymorphic parsing via `Topic.from_subject(subject)`.

**Agent topic pattern**: `agent.{class}.{id}.{thread_id}.{display_id}.{run_id}.{event_type}.{event_name}.{event_id}`

**Process topic pattern**: `process.{class}.{id}.{walkthrough_id}.{event_type}.{event_name}.{event_id}`

**Pipeline topic pattern**:
`pipeline.{source_type}.{source_id}.to.{target_type}.{target_id}.{run_key}.{event_name}.{event_id}`

**Topic narrowing**: PartialTopic (wildcards) → ClassTopic (class-level) → InstanceTopic (fully specified). Each topic
has `execution_context_id` (run_id for agents, walkthrough_id for processes).

### Publishers and Subscribers

| Component      | Protocol  | Durability | Use Case                                     |
| -------------- | --------- | ---------- | -------------------------------------------- |
| `JSPublisher`  | JetStream | Durable    | Workflow events, event replay, audit trail   |
| `NCPublisher`  | NATS Core | Ephemeral  | Real-time UI updates, discovery              |
| `JSSubscriber` | JetStream | Durable    | Workflow dispatchers, consumer groups        |
| `NCSubscriber` | NATS Core | Ephemeral  | Discovery responses, ephemeral notifications |

Both publishers extend `AbstractPublisher[TEvent]`. Both subscribers extend `AbstractSubscriber[TEvent]` with generic
event type. OTEL trace context propagated via `NATSMessageHeaders`.

`JSSubscriber` acks before processing and sets explicit redelivery config (30s AckWait, max 5 deliveries) instead of
inheriting server defaults; on start it updates already-deployed durable consumers in place, since nats-py silently
ignores the config passed to `subscribe` when the durable consumer exists. Delivery is therefore at-least-once —
handlers (dispatchers) must tolerate duplicate events.

### Topic Managers

Subject string builders that construct NATS subjects. Each manager provides methods like
`get_subject_for_all_events_in_agent()`, `get_subject_for_specific_event_in_agent()`, etc.

- `AgentTopicManager` — agent subjects with DISPLAY_EVENT / CONTROL_EVENT type segments
- `ProcessTopicManager` — process subjects
- `PipelineTopicManager` — pipeline subjects

### RPC

Request-reply pattern for config fetching (decouples config from event payloads):

- `AgentConfigClient.fetch_config(class, id)` → sends `FetchAgentConfigRequest` → receives config dict
- `ProcessConfigClient.fetch_config(class, id)` → same pattern
- Subject: `aihub.rpc.config.{entity_type}.{class}.{id}`
- Unanswered requests are sent once more, then raise `TimeoutError`; an error reply raises `RequestFailedError`

### Polling

`JSPoller` — generic JetStream batch poller. Yields `PolledMessage` with `.event` (deserialized BaseEvent), `.ack()`,
and `.nak()`. Used by sensors and consumers that need explicit batch processing.

## Dispatcher and Workflow

### BaseDispatcher

Abstract orchestrator that drives workflow execution. Handles:

- Event routing: receives events on NATS, stores in `JetStreamEventStore`, checks step readiness
- Step execution: builds kwargs from event mapping, executes step method, publishes returned events
- State management: all state in JetStream (events) + Redis (steps via `StepStore`). No instance state on the dispatcher
  — enables horizontal scaling and load balancing via JetStream consumer groups.

`JetStreamEventStore` replays only the runs in progress at startup. Their start sequences live in the shared
`InProgressRunRegistry` (Redis sorted set per stream). They are recorded when a start event is seen and forgotten in
`delete_all` at teardown, and never recorded once their `StepStore` marker says they completed or crashed. The replay
covers the stream's last 10,000 messages and drops runs that are over; a recorded run that started earlier is loaded
alone (`EarlierRunLoader`, through its own subject) when its next event arrives, so a run nobody resumes costs nothing.
Until a marker key says the registry was filled, the store replays the whole stream once. Replaying the whole stream
OOM-killed NATS on agent restarts (ADR `2026_12_07_event_store_replays_only_runs_in_progress`). Keep the live
subscription created before the replay consumer, with `DeliverPolicy.NEW`: the overlap between the two is deduplicated
by event id, but a gap would lose events.

`StepStore` splits its keyspace deliberately: per-run step data lives under `steps:{execution_context_id}:*` and is
cleared by `delete_all` at teardown, while the terminal `completed`/`crashed` markers live under
`step_markers:{execution_context_id}:*` so they survive it. Those markers are what make a redelivered terminal event a
no-op, so they must outlive the teardown that writes them — keeping them in a separate namespace makes that independent
of the order in which a dispatcher deletes and marks. Do not collapse the two prefixes.

### DispatchableWorkflow

Abstract base class for both agents and processes. Methods annotated with `@step` (agents) or `@process_step`
(processes) become workflow building blocks.

Step annotations store:

- `_input_event_mapping`: which event types each parameter expects
- `_output_events`: which event types the step can produce
- `_size_requirements`: how many events of each type are needed

Key methods:

- `get_steps()` — all annotated step methods
- `get_steps_waiting_for_event(event_class)` — steps that handle a specific event type
- `get_input_events()` / `get_output_events()` — all event types consumed/produced

## Authentication and Authorization

### Auth Handlers

`AuthHandler` (abstract) → extracts/validates credentials from HTTP requests → returns `UserIdentity`.

| Handler                       | Mechanism                                  |
| ----------------------------- | ------------------------------------------ |
| `KeycloakAuthHandler`         | Keycloak OIDC (JWT + JWKS)                 |
| `TokenAuthHandler`            | Simple token validation                    |
| `BearerAuthHandler`           | Bearer token header                        |
| `TokenAndOauth2Handler`       | Combined token + OAuth2                    |
| `OpenWebuiAuthHandler`        | OpenWebUI pipe's signed user headers       |
| `OpenWebuiSessionAuthHandler` | OpenWebUI's session cookie, one route only |

`OpenWebuiAuthHandler` checks the user the OpenWebUI pipe functions name next to OpenWebUI's bearer, the superuser's
token: an HMAC-SHA256, keyed by `AUTH_OPEN_WEBUI_SIGNING_SECRET`, over
`ts:<unix seconds>,name:<url-quoted name>,email:<email>`, refused once the timestamp is more than
`SIGNATURE_MAX_AGE_SECONDS` (300) from the API's clock either way. The named user must exist in Keycloak and be enabled,
since OpenWebUI keeps its own session after Keycloak deletes or disables them. `TokenAndOauth2Handler` lets
`OpenWebuiAuthHandler` alone answer a request carrying `X-OpenWebUI-Signature`: every refusal of it (signature, unknown
or disabled user, tenant) is final, never tried on `TokenAuthHandler`, which authenticates the bearer's owner. Requests
with no signature, such as OpenWebUI's own OpenAI connections forwarding unsigned user headers, still fall through. The
pipes sign each request as httpx sends it (`AuthenticationService.sign_request` passed as the client's `auth`), never
when building headers, because a dialog's answer reuses the headers of the turn that opened it. Change the signed
message in the handler and both `infra/deployment/templates/openwebui_functions/{aihub,openai}_pipeline.py` together;
`test_pipe_signed_headers.py` checks that they agree.

Both pipes build a turn's headers with `AuthenticationService.prepare_turn_headers`, which sends the language chosen in
OpenWebUI (its prompt variable `{{USER_LANGUAGE}}`) as `Accept-Language`. The browser's own languages follow it, for a
request without the variable and for a language the API has no texts in; `I18nMiddleware` takes the first supported one.
OpenWebUI's setting never changes the browser's header. OpenWebUI functions are single files, so each pipe carries a
copy of the helper: change both together.

`OpenWebuiSessionAuthHandler` identifies whoever views something the API serves on OpenWebUI's own origin (knowledge
figures in sources, ADR `2026_11_17_knowledge_figures_served_through_openwebui_session_proxy`): it checks the `token`
cookie's signature locally with `OpenWebuiSettings.SECRET_KEY`, asks OpenWebUI's session endpoint
(`OpenWebuiSessionLookup`) whose it is, refuses disabled Keycloak users, never sets `is_sys_admin`, and caches the
identity by the token's hash for a minute. It is meant for image-style GET routes only; any route that changes state
must keep a bearer token, since the cookie arrives without the caller's intent.

Tests and playground servers use `TestAuthHandler` from `swiss_ai_hub.core.testing.auth_utils`, which bypasses token
parsing and returns a fixed identity built from the constants in `test_identity.py`. It lives under `core.testing` — not
`core.auth` — so it cannot be imported into production code by accident.

Sysadmin-only endpoints (those requiring the `AIHubSysAdmin` Keycloak realm role) are NOT protected by a separate auth
handler. They use `Security(self.sys_admin_user())` from the `Controller` base class, which wraps `authenticated_user()`
and gates on `UserIdentity.is_sys_admin`. The flag itself is populated by the regular auth handlers from the JWT roles
claim (or, for the static superuser token only, via `KeycloakAdminService.get_user_realm_roles`). `TokenAuthHandler`
never sets it for a token a user issued, even a sysadmin's: such a token is held to its owner's tenant roles (ADR
`2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass`). `OpenWebuiAuthHandler` never sets it either: it runs
first on every route, and its signed headers prove only who the user is. A sysadmin arriving that way is marked
`openwebui_sys_admin` instead, which `AccessChecker.from_user` turns into `SYS_ADMIN_OPENWEBUI_ACCESS_RULES`
(`aihub.user.>`) under the tenant ceiling, the same rule the OpenWebUI sysadmin group carries.

### Permission System (AccessChecker)

Hierarchical permission matching: `aihub.[user|admin].<resource>.<subresource>.<id>`

**Wildcards**: `*` (single level), `>` (multi-level), `?*` (any single with value), `?>` (any remaining)

**AccessLevel**: `ACCESS_ADMIN` > `ACCESS_USER` > `ACCESS_DENIED`. Admin rules implicitly grant user access.

### KeycloakAdminService

Static-method service wrapping the Keycloak Admin API. Encodes platform-specific knowledge of the `/tenants/` hierarchy
and the `AIHubSysAdmin` realm role. Selected methods:

- `tenant_exists(tenant_id)` / `filter_existing_tenant_ids(ids)` — authoritative existence check (Keycloak owns
  existence, not Mongo). Use these before trusting `TenantMetadataEntity` data.
- `get_tenant_group(tenant_id)` / `get_all_tenant_groups()` / `create_tenant_group(tenant_id)` — group lifecycle.
- `assign_user_to_tenant(user_id, tenant_id)` / `remove_user_from_tenant(user_id, tenant_id)` /
  `get_tenant_members(tenant_id, ...)` / `count_tenant_members(tenant_id)` — membership.
- `get_user_realm_roles(user_id)` / `get_user_ids_with_realm_role(role_name)` — realm role lookups.
- `get_active_tenant_id(user_id)` / `set_active_tenant(user_id, tenant_id)` / `clear_active_tenant(user_id)` /
  `get_user_ids_with_active_tenant(tenant_id)` — active-tenant attribute (per ADR `2026_04_07`).
- `get_superuser_id()` (memoized) / `assign_superuser_to_tenant(tenant_id)` (idempotent) — superuser membership; the
  latter is called from startup-tenant bootstrap and `TenantAdminService.create_tenant_metadata` (per ADR
  `2026_04_15_superuser_added_to_every_new_tenant`).

**Key methods**:

- `AccessChecker.from_user(user)` — create checker from UserIdentity (carries `is_sys_admin` and `token_scope` through)
- `.has_access_to_agent(agent_class, agent_id)` → bool
- `.has_access_to_process(process_class, process_id)` → bool
- `.has_access_to_service(service_name)` → bool
- `.access_level(permission_template)` → AccessLevel

The agent and process instance rule builders raise `ValueError` for an id that is not one plain token (`None`, empty, a
wildcard, a dot). A `None` id would otherwise render as `process.None.None`, which `aihub.user.>` matches.

**Sysadmin short-circuit**: When `UserIdentity.is_sys_admin=True`, `access_level()` returns `ACCESS_ADMIN`
unconditionally, bypassing both the tenant-ceiling and user-rule stages. Sysadmins may have `acting_within_tenant=None`.
The auth pipeline (`AuthHandler._resolve_tenant_by_id` / `_resolve_active_tenant`) also skips the `UserTenantRoleEntity`
membership check for sysadmins. See ADR `2026_04_15_sysadmin_implicit_admin_access.md`. `openwebui_sys_admin` identities
get no short-circuit (see Auth Handlers above).

**Token scope**: `UserIdentity.token_scope` (access rules in the same grammar, `None` when the credential is not
limited) is a third tier: `access_level()` returns the lowest of tenant, roles and scope, so `aihub.admin.>` behaves as
no scope. The scope covers the service gate too. Checks that consult no roles use the classmethods `scope_permits`,
`scope_permits_agent`, `scope_permits_agents` (a thread lies within a scope only when all its agents do),
`scope_permitted_agents` (one checker for many agents, as a listing needs) and `scope_permits_every_agent`.
`ChatService.event_within_token_scope` filters a run's response per event. `ThreadEntity.within_token_scope` (async)
applies the rule to a thread's stored agents and every agent with an event in it
(`PersistedAgentEventEntity.agents_by_thread`, which leaves out the members' own messages, published as
`PersistedAgentEventEntity.USER_AGENT_CLASS`). `token_scope` is serialized with the identity, so it rides in
`StartEvent.user` into agent runs, where every injected `AccessChecker` applies it; `scope_only()` is a checker of the
scope alone, for a step that otherwise consults no rules (`UserScopedRetrievers.narrowing_checker`). `BearerToken.scope`
stores it (default `AccessChecker.FULL_ACCESS_RULE`, which rows from before scopes load with); `TokenAuthHandler` passes
it on for user-issued tokens, and `None` for the static token and for a scope that grants full access, so such runs look
like a login's. `scope_grants_full_access` decides who may create tokens. See ADRs
`2026_12_14_api_token_scope_as_third_access_ceiling.md` and `2026_12_15_token_scope_travels_into_agent_runs.md`.

## Internationalization (i18n)

**Default locale**: English (`en`). **Required**: `de`, `en`, `fr`, `it`.

**LocaleString**: Multi-language container. `LocaleString(de="Hallo", en="Hello", fr="Bonjour", it="Ciao")`. Methods:
`in_locale(locale)`, `from_i18n_path(path)` (load from YAML), `as_form(label)` (create `LocaleInput`).

**LocaleHandler**: Runtime resolution. Fallback: requested → `en` → first available.

**Translations**: YAML files at `i18n/translations/{scope}/{name}.{locale}.yml`. Accessed via dot notation:
`lib.events.start_event.name`. Scopes: `lib`, `bot`, `api`, `agent`, `process`, `action`.

## Persistence

**Pattern**: a `Document` + repository methods as `@classmethod`. Schema and data access in one class. MongoEngine is
being replaced by Beanie (#1634): the entities in `BeanieInitializer.DOCUMENT_MODELS` are Beanie documents with `async`
repository methods, every other one is still MongoEngine. How to port one, and how callers change:
`persistence/README.md`.

```python
class RoleEntity(Document):
    meta = {"collection": "roles", "indexes": [{"fields": ["name"], "unique": True}]}
    name = StringField(required=True, unique=True)
    access_rules = ListField(StringField(), default=list)

    @classmethod
    def get_access_rules_for_roles(cls, role_names: list[str]) -> set[str]:
        return {rule for role in cls.objects(name__in=role_names) for rule in role.access_rules}
```

**Key entities**: `RoleEntity` (access rules; every role belongs to exactly one tenant), `TenantMetadataEntity` (tenant
display metadata — name, description, access rules, roles for later members; **NOT** the source of truth for tenant
existence, Keycloak's `/tenants/<id>` group is — verify via `KeycloakAdminService.tenant_exists()`),
`UserTenantRoleEntity` (tenant-scoped role assignments), `ThreadEntity` (conversations), `PersistedAgentEventEntity` /
`PersistedProcessEventEntity` (event storage), `AgentConfigEntity` / `ProcessConfigEntity` (configs),
`UserDashboardEntity` (dashboard config), `NotificationEntity`, `LocaleStringEntity`.

**Open HITL requests are matched by id**: `PersistedAgentEventEntity.open_human_in_the_loop_requests_for_thread` returns
the thread's requests no response names in `request_event.event_id`, oldest first; the request query reads control
events only, since every request is persisted as a control and as a display event. `ChatService` answers the newest open
input or chat request with the next chat message, and the API's open-chat-HITL check uses the same method. Comparing
request and response counts, as before, routed the second message of a thread with an earlier, answered HITL to that
request. `HumanInTheLoopQuestionsRequestEvent` is a chat request, so every client can answer it: the OpenWebUI pipe
sends the dialog's answers as JSON in the response event itself, and a typed reply (any client, or OpenWebUI after a
cancelled dialog) takes the path above. Its `HumanInTheLoopChoiceQuestion` (1–3 `HumanInTheLoopChoiceOption`, the
recommended one first) and option lengths are capped as OpenWebUI's `request:user_input` caps them.

**Only the run's user answers**: `ExternalAgentEventDistributor.refuse_answer_from_another_user` refuses a HITL response
from a thread member who did not start the run (`PersistedAgentEventEntity.user_id_of_run`, read from the persisted
control StartEvent) before anything is published, so a refused answer is never stored and never closes a request.
`ChatService.ensure_answered_by_run_user` turns that into a 403 before a subscriber starts. A run without a known user
(scheduled, or its StartEvent never persisted) accepts any member, and the agent checks `responded_by` again.

**Vector store — children are not persisted**: `PartitionAwareMilvusVectorStore.add` strips `NodeRelationship.CHILD`
before serializing. LlamaIndex packs every relationship into `_node_content` inside Milvus' dynamic field, which is
capped at 65536 bytes, and a hierarchical summary node carries one entry per descendant — so a wide summary tree fails
the insert outright. The edge is recoverable because each child persists its own `PARENT`, which is that edge's exact
inverse; read it that way rather than expecting `child_nodes`, which comes back `None`. `add` also verifies the dynamic
field fits before writing any node, so a new metadata key that reintroduces the overflow fails with the offending
document and node named instead of Milvus' `code=1100`.

**Vector store — partition layout**: a knowledge collection has 1023 manual partitions plus `_default`, and a
namespace's nodes live in the partition its name hashes to. Creating the partitions takes 15–25 s while the collection
is already visible, so `PartitionAwareMilvusVectorStore.partition_state()` tells three layouts apart: `COMPLETE` (all
1023), `LEGACY` (none, and no `MANUAL_PARTITIONS_MARKER` in the schema description, which the factory writes at
creation) and `PARTIAL` (anything else). Only the first two are cached; `PARTIAL` is read again every time, because
caching it is what sent a whole process's writes into `_default` (#1923). `add` completes a `PARTIAL` collection before
writing; reads and deletes go through `document_partition_names`, which adds `_default` and skips hashed partitions that
do not exist yet. `stranded_nodes` / `restore_stranded_nodes` / `delete_stranded_nodes` are the primitives the
pipeline's `DefaultPartitionRepairService` moves stranded nodes with.

## Infrastructure Settings

~20 Pydantic `BaseSettings` classes for external service connections. Environment variables are NOT auto-loaded — they
must be loaded explicitly when constructing settings instances.

| Settings Class         | Service                | Env Prefix  |
| ---------------------- | ---------------------- | ----------- |
| `AIHubSettings`        | Core API config        | (various)   |
| `NatsSettings`         | NATS broker            | `NATS_`     |
| `MongoSettings`        | MongoDB/FerretDB       | `MONGO_`    |
| `RedisSettings`        | Valkey/Redis           | `REDIS_`    |
| `MilvusSettings`       | Milvus vector DB       | `MILVUS_`   |
| `S3StorageSettings`    | SeaweedFS/S3           | `S3_`       |
| `LangfuseSettings`     | Langfuse observability | `LANGFUSE_` |
| `LiteLLMProxySettings` | LiteLLM gateway        | `LITELLM_`  |
| `MineruSettings`       | Document parsing       | `MINERU_`   |
| `RcloneSettings`       | Cloud sync             | `RCLONE_`   |
| `JiraSettings`         | Jira read by agents    | `JIRA_`     |

OpenTelemetry: `SmartTracer` for span creation, `@trace_fn` decorator for automatic function tracing.

`TelemetryRedactor` masks credentials in every log record and exported span: values of secret settings,
known shapes (`sk-…`, `Bearer …`, JWT, `enc:v1:…`) and values under a secret name (`client_secret=…`, `"password": "…"`).
It is a safety net. Keep secrets in `SecretStr`, because an unknown shape under a harmless name is not recognised.

## Displayers

Real-time event emission for streaming LLM output to the UI:

- **EventDisplayer**: Core class. `display_chunk(text)` → `ChunkEvent`, `display_thought(text)` → `ThoughtEvent`,
  `display_llm_stream(stream)` → full streaming with token counting, `display_llm_costs()` → cost events. The returned
  `LLMEvent.finish_reason` is the last stop reason a chunk reported (`raw.choices[0].finish_reason`), so a blueprint can
  mark an answer the output limit cut short (`length`); nothing in the platform marks it on its own.
  `display_llm_stream(ticket_site="https://acme.atlassian.net")` corrects a link to a Jira ticket with a host the model
  made up, in the chunks and in the returned event alike: an address ending in `/browse/KEY` that stands in none of the
  messages gets that site (`TicketLinkCorrector`).
- **StreamProcessor**: Buffers and flushes output by `ContentType` (REGULAR vs THINKING). Call `process_chunk(delta)`
  for each streaming chunk, then `finalize()` to get the aggregate response.
- **TagParser**: Parses `<think>...</think>` tags from LLM reasoning output, splitting into thinking vs regular content.
- **StreamBuffer**: Auto-flush buffer with configurable thresholds (sentence boundaries, character count).
- **StreamedToolCalls**: Puts a streamed answer's tool calls together from every delta of the raw chunks. llama-index's
  `update_tool_calls` keeps only a chunk's first delta, and Kimi-K2.6 through LiteLLM streams parallel calls in one
  chunk, so every call but the first was dropped and no model ever ran two tools in one decision.

## Generative AI Utilities

| Module                   | Purpose                                    | Key Entry Points                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ------------------------ | ------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `memory/`                | Agent-scoped memory (user + org)           | `AgentMemory.add_user_memory()`, `search_user_memory()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `retrieval/`             | RAG node retrieval                         | `retrieve_nodes()` (dense results below `KnowledgeRetrieverConfig.min_similarity`, default 0.35, are dropped before neighbours and summaries are fetched; ADR `2026_10_12`), `condense_standalone_question()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `retrievers/`            | Vector store abstraction                   | `KnowledgeRetriever`, `BaseRetriever`, `MetadataFilterPair.to_llama_index()` (runtime filter: a text value matches a scalar or a list item, numbers by equality, booleans as `"true"`/`"false"` because llama-index filters reject them)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `knowledge_documents/`   | Whole-document read access                 | `KnowledgeDocumentReader.list_documents()`, `.load_document()`, `.load_document_by_path()`, `KnowledgeDocumentListing.matching_glob()` / `.matching_regex()`, `KnowledgeContentSearch.search()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `rerank/`                | Result reranking                           | `rerank_nodes()` (via LiteLLM)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `guards/`                | Input/output guards                        | `agent_description_guard`, `context_sufficient_guard`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `processors/`            | Retrieval post-processors                  | `ParentSummaryPostProcessor`, `VectorPrevNextPostProcessor`, `ScoreScalerPostProcessor`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `resources/`             | LLM/embedding model configs, token budgets | `LLMConfig`, `EmbeddingModelConfig`, `RerankingModelConfig`; `ModelTokenBudget` / `ModelTokenizer` (`tokenizers/`): an embedding or reranking model whose LiteLLM entry declares `aihub_tokenizer` and `aihub_input_overhead_tokens` is counted in-process with its vendored tokenizer (`tokenizers/vendored/`, own MIT `LICENSE` + `SOURCE.json`); undeclared models keep tiktoken and the safety factors. `LiteLLMBase.token_budget()` builds it, `token_counter` stays tiktoken (ADR `2026_10_30_count_tokens_with_the_models_own_tokenizer`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `document/`              | Document loading and parsing               | `DocumentExtractor` (S3 → title + content), `DocumentLoaderSelector`, `MineruLoader` and `MarkItDownLoader` (conversions cached by content hash in the `parse-cache` bucket, `MineruParseCache` / `MarkItDownParseCache`; before the cache, `MineruTextLayerRepair` fills table cells MinerU left empty and corrects I/l mix-ups in table rows from the PDF's own text (`PdfTextLayer`, looked up through `PdfLineIndex`), only where a line on the row's own page matches the row exactly; after the cache, `MineruInlineLatex` rewrites the inline LaTeX MinerU writes for ordinary text (`$1^{\text{er}}$`, `$52^{\mathrm{bis}}$`, `$\mathrm{CO}_{2}$`, `$50\%$`) as plain text and leaves formulas alone, so exact search and classification see "1er", "52bis", "CO2"; the agent's `AttachedFileSectionCache` keeps attached files' sections and embeddings there under `attached-files/`, through the exported `ParseCacheBucket`; xlsx streamed by `XlsxMarkdownConverter`, not MarkItDown, with each sheet's pictures from `XlsxSheetImages` as data-URI images that become figures like Word's), `EmlLoader`, `MarkdownStructuralNodeParser`, `DocumentClassifier` (closed-set type + attributes, see below) |
| `prompting/`             | Few-shot examples, language detection      | `FewShotExample`, `check_language()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `chat_history/`          | Chat context management                    | `limit_chat_history()`, `extend_chat_history_with_user_memory()`, `extend_chat_history_with_organization_memory()`, `usable_input_budget()` / `estimate_prompt_tokens()` (input-size guard — note `limit_chat_history` cannot bound a single oversized message -- `ChatMemoryBuffer.get` falls through to `chat_history[-1:]` (llama-index-core 0.14.22))                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `routing/`               | LLM-based event routing                    | `route_to_event_using_llm()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `structured_extraction/` | Records from one document, runtime schema  | `RecordSchemaBuilder.build()`, `RecordExtractor.extract()`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |

`retrieval/combine_nodes_in_order()` renders retrieved nodes as `<REFERENCE_DOCUMENT …>` blocks, one per document. The
header carries the document's id, source, title, version and timestamps, then the fields of the record it was synced
from (`IngestedNode.record_fields`: a Jira issue's status, a Confluence page's space), each cut at
`MAX_RECORD_FIELD_CHARACTERS`. `IngestedNode.from_llama_index_node` fills `record_fields` from the keys the pipeline's
frontmatter step listed in `excluded_embed_metadata_keys`, the one marker that tells them apart from platform metadata
(aihub-core-private#362). A round trip through a llama-index node drops that list, so code holding `IngestedNode`s keeps
them (`rerank_nodes` returns the nodes it was given, re-scored) instead of converting back. `language` is not in the
header: ingestion detects none.

`knowledge_documents/` gives agents whole-file access to knowledge collections next to vector search.
`KnowledgeDocumentReader.list_documents(collections)` returns a `KnowledgeDocumentListing` of fully ingested documents
(id, path relative to the collection's **folder**, filename, title, type), loaded without their text and sorted by
database, collection and path. `matching_glob()` and `matching_regex()` chain, and `dated_within(PathDateRange)` keeps
every document its path does not date outside a period and returns the `PathDateCounts` (CPU-bound: async callers run it
in `asyncio.to_thread`):

- **Glob:** the shell/ripgrep dialect, matched against the whole path, ignoring case, with `{a,b}` expanded.
- **Regex:** searched anywhere in the path, on the `regex` engine with one time budget per call.
- **Limits:** patterns over 500 characters and brace globs over 64 alternatives are rejected.
- **Both:** NFC-normalised.

`load_document()` and `load_document_by_path()` take the caller's allowed collections, so an id or path from any other
collection is reported as not found. Pending documents raise `KnowledgeDocumentPendingError`. A collection that does not
exist or is being deleted fails the whole call with `KnowledgeCollectionNotFoundError`. `start`/`end` read a character
range, cut in the database (`RefDoc.first_with_text_range`, `$substrCP` in code points, Python slice semantics), so a
range of a large document never brings the rest of it into the process, and `text_length` reports the full length.
Nothing here reads agent configuration or checks access: the caller passes the agent's configured collections narrowed
to those the asking user may read, since a profile is checked only against whoever saved it. In the agent package,
`KnowledgeToolScope.collections()` computes exactly that list, as `KnowledgeReference`s naming each database by its
vector collection name; `KnowledgeCollectionResolver.pair_of()` turns one into the `BucketNamespacePair` the readers
take, since that name can differ from the bucket name.

`KnowledgeContentSearch.search(collections, query, is_regex=, case_sensitive=, path_globs=, offset=, limits=)` finds
every fully ingested document whose parsed text contains an exact term or matches a regex. A document must match every
glob in `path_globs`, so a caller that restricts a model to part of a collection passes its own glob next to the model's
and the model can only narrow. Unlike vector or BM25 retrieval it is exhaustive: pages of `max_documents` (default 20)
are walked with `next_offset` until it is None. Each `KnowledgeContentMatch` carries the summary, the first
`max_lines_per_document` (5) matching lines, located by `start`/`end` offsets that `load_document` takes, and the total
`matching_line_count`. It has the same trust rule and collection errors as the reader. How it works:

- **Index for literals, scan otherwise.** A literal with three word characters in a row first asks the trigram index
  (`KnowledgeTextIndex`, a read-only SQL role on FerretDB's PostgreSQL, `KNOWLEDGE_TEXT_INDEX_*`) for candidate ids,
  then FerretDB runs the scan's own filter on just those (`RefDoc.search_ingested_ids_among`), so both paths return the
  same result. Regexes, short or common terms (over 500 candidates or 0.5 s), and databases whose index is missing,
  invalid or stamped with another DocumentDB version scan `__data__.text` with `$regex`, bounded by one
  `timeout_seconds` budget (5 s) passed as `maxTimeMS`. `KnowledgeTextIndexQuery` builds the `LIKE` patterns: escaped,
  composed and decomposed, and with `_` for letters PCRE2 folds but `lower()` does not (`µ`/`μ`, `σ`/`ς`, …, never
  `s`/`i`). The backup's `ferretdb_text_index_job` builds and stamps the indexes; see ADR
  `2026_10_08_trigram_index_for_knowledge_content_search`.
- **Two engines.** The database (PCRE2, prefixed `(*UCP)` so `\w`/`\b` handle umlauts) only finds candidates; Python's
  `regex` decides the lines, and a candidate without one is dropped. A pattern PCRE2 rejects raises
  `InvalidSearchPatternError`; so do empty, empty-matching, over-500-character and fuzzy (`{e<=1}`) queries.
- **Cost.** The backend decompresses the whole row, both text copies included, for every filter operator, projection and
  sort. The regex is listed first and candidates are ids only (sorted by `_id`; the source only for a glob); metadata
  and text are read one candidate at a time, so a page holds one document's text at once. Measured at 5,000 × 100k
  characters: about 1 s per scan on lz4-compressed rows, 2.5 s on PostgreSQL's default pglz (#1024); a selective literal
  through the index takes tens of milliseconds.
- **Ranking by meaning.**
  `KnowledgeSemanticSearch.rank(collections, query, *, path_globs=, passages_per_document=2, user=, budget=)` returns a
  `KnowledgeSemanticRanking`: the documents in scope ordered by their closest chunks (Milvus `group_by_field` on
  `document_id`, `PartitionAwareMilvusVectorStore.passages_grouped_by_document`), with `documents_in_scope`, `unranked`
  (documents without any indexed passage) and `capped` (more had passages than `MAX_RANKED_DOCUMENTS`, 1,000). The chunk
  index has no path field, so the globs are resolved through the listing into document ids and each search is filtered
  to exactly those (`IDS_PER_FILTER` 10,000; 200,000 ids were measured to work on Milvus 2.6). Each database is searched
  with its own embedding model (`ReferencedKnowledge.embedding_model_of`); raw scores order documents within one model
  only, and the models' rankings are merged by reciprocal rank fusion (k=60). Stores come from
  `ExistingMilvusVectorStores.find`, which returns None for a missing collection instead of creating it, and builds each
  store once per process. Milvus failures raise `KnowledgeSemanticSearchUnavailableError`; the `budget` bounds the
  listing and every search.
- **Selections.** `KnowledgeDocumentSelector.resolve(collections, selection, limit, restricting_glob)` turns a
  `KnowledgeDocumentSelection` (`any_of` `KnowledgeDocumentCriteria`: collection, path glob, path regex, content query,
  ids; AND within one, OR across; a path is relative to its collection, so a collection is named by `collection`, as
  `database/collection` like `KnowledgeDocumentSummary.collection_name`, and one outside the caller's selects nothing)
  into the documents it describes, sorted and cut at `limit` with `truncated`. One `KnowledgeSearchBudget` covers the
  listing (`list_documents(..., budget)`) and every content query, and a content query is one id-only search per
  collection (`KnowledgeContentSearch.matching_ids`, through the trigram index for a literal as `search` does, no text
  loaded, no per-line check, so it may count a document the line check would drop), with the restricting glob next to
  the criterion's own, so a model's selection can only narrow the caller's. The record-extraction capability resolves
  the selection a model wrote this way rather than trusting a list of ids, with its ceiling as `limit`. A selection has
  one period, `path_date_range` (`PathDateRange`, either bound open, its bounds dumped as ISO text in every mode because
  events are persisted as BSON, which has no plain date), applied after the entries to their union, before `limit`; the
  result then carries `path_dates` (`PathDateCounts`: in range, excluded, undated, the years the excluded paths are
  dated in, and up to ten of them within 2,000 serialized bytes, each cut at 200 characters). Without a period the
  result is unchanged and `path_dates` is None. Its `metadata_filter` (`DocumentMetadataFilter`: `types` and
  `DocumentAttributeCondition`s, #2348, ADR `2026_11_26_documents_selected_by_ingested_type_and_attributes`) is applied
  next, by code against what classification stored (`KnowledgeDocumentListing.with_metadata`): an unclassified document
  or an empty value is unknown and kept, so is a type next to a wanted one (`_RELATED_TYPES`: invoice with credit note,
  offer and receipt, offer with order, contract with policy and SLA) and an attribute the primary type does not carry;
  text matches by containment ignoring case and punctuation, `|` separating alternatives, and a value spelled nearly
  like it (`SIMILAR_TEXT_RATIO`, "Hooi AG" for "Hooli") is unknown rather than excluded; dates and amounts by range (a
  stored date covers its precision's span; a period with one end is excluded only when that end puts it outside), and
  the selection's period is matched against `document_date` too, unknown where the type has none. The result's
  `metadata` (`DocumentMetadataCounts`) counts matched, excluded and unknown documents, with left-out paths bounded like
  `path_dates`'. A filter that would leave out every document is set aside (`set_aside`): every document is kept and the
  judge decides. `DocumentTypeCatalog.named_in` tells whether a message names a type (its name, the name's last word or
  a cue word, at a word start), and `DocumentAttributeCondition.stated_in` whether a text states a condition's value
  (text or amount bound).
- **Dates in paths** (#2349, ADR `2026_11_21_document_periods_matched_against_path_dates_by_code`).
  `PathDateParser.parse(path, today)` gives the period a path dates its document in, or None, and never narrows on
  doubt. Per segment (the extension stripped from the last, each `DateTextParser.normalized`): ISO and compact days
  (counters such as `_001` or `-0001` after them are fine, a `.digit` suffix is not), day-first dot, dash and underscore
  dates with a four-digit year (**always day first**: `04-06-2026` is 4 June; one invalid that way gives no date, never
  swapped), `dd.mm.yy` only with two-digit day and month (`06-04-26` makes the path unknown), day + month name + year,
  quarters (`Q1 2026`, `2026_Q1`, `T1`, `1. Quartal`, `primo trimestre`), month name + year in de/en/fr/it (plus `gen`,
  `mag`), `2026-03`/`03.2026`, `202603` as a folder only, and years. Digit guards and an identifier stop-list (`Nr`,
  `SIA`, `ISO`, `RE`, `v`, …) keep numbers from reading as dates; years outside 1990 to next year give none. A year
  glued to letters that no pattern reads (`rev2025`, `Stand2025`, `2025er`) makes its segment unknown, unless it is
  glued to a stop-listed identifier (`RE2025-003`). A segment writing a range or a list (a joiner next to a leftover
  month, quarter, day fragment or year; own dates that do not nest; a leftover month or quarter word, or a bare day
  number, next to a finer date) is read as `PeriodTextParser`'s span only if it covers every date the segment states and
  is wider than each, otherwise the path is unknown. A bare day number counts before a date (`1-15 März 2025`) and after
  one with a connector or a spaced dash (`2025-03-01 - 15`), never as a counter glued on with `_` or `-`. A segment that
  is no span and makes its date one end of an open period is unknown (`_OPEN_BOUND`): a word before it (`_OPEN_BEFORE`:
  `ab`, `seit`, `since`, `dès`, `dal`, `bis`, `vor`, `pre`, `up to`, `through`, …, with up to two fillers such as
  `Mitte`, `Ende`, `fin`, `mi` in between), a word after it (`_OPEN_AFTER`: `heute`, `present`, `ff`, `und älter`,
  `und später`, `onwards`, `or later`, `to date`, `à ce jour`, `ad oggi`, …), or a sign between it and the segment's
  edge (`2020+`, `2020-`, `-2019`, `>2020`, `<2020`); whole words only, so `Update 2025` or `Mitarbeiter 2025` keep
  their year. A two-digit day number equal to its month's own (`03 März 2026`) reads as the whole month, and a dash
  joins a day to a month name only unspaced (`15-mar-2025`, not `Kapitel 3 - März 2025`). Folders nest (`2026/03/14/`; a
  month, quarter or day folder counts only under a folder dated exactly a year or a month), the shortest date wins, and
  dates of different segments that do not nest make the path unknown. Results are memoised as tuples
  (`PARSED_PATHS_CACHED`, 50,000). `PathDateRange.verdict_of` sorts a path date into `PathDateVerdict` WITHIN,
  OVERLAPPING, OUTSIDE or UNDATED, bounds inclusive. `PathDateParser.folder_dates(folders, today)` gives each folder of
  a path the date it is when it is nothing but a date (a year, month or quarter folder, also under its dated parent:
  `2025/q1`), None otherwise (`invoices-2025`); the KEA uses it to take date folders that repeat a period out of a
  model's location. `PathDateParser` and `NormalizedDate` are exported for it.
- **Limits.** Case folding is simple, so `ß` never matches `SS`. Decomposed (NFD) text is matched for literal text but
  not by a class such as `[üu]`. `$` does not match before `\r\n`. DocumentDB rejects numbered backreferences (`\1`);
  named ones, `(?P<x>…)(?P=x)`, work. PCRE2 reports hitting its backtracking limit as no match, so ambiguous nested
  repetition such as `(x+x+)+` can silently miss documents.

`structured_extraction/` pulls records out of one document with a schema decided at request time (issue #1949, ADR
`2026_10_02_runtime_record_schemas_for_structured_extraction`). Both entry points take their model as an argument and
read no agent configuration:

- **`RecordSchemaBuilder.build(description, llm, t, record_kind=None)`** returns a validated `RecordSchema`: primitive
  fields only, at most `DEFAULT_MAX_FIELDS`, names normalised to snake_case. `record_kind` says what one record stands
  for ("invoice"); it is kept on the schema and worded into both prompts, which without it are unchanged. It calls a
  copy of `llm` at temperature zero and raises `InvalidRecordSchemaError` (a `ValueError`) rather than degrading, since
  without a schema there is nothing to extract. Documents are read with the field descriptions alone, so the prompt
  repeats there what the request says about a value, and sets no default of its own: "after discount" as a default
  turned unit prices into line totals. A field whose `meaning` is `undefined` (values only a contract tells apart, and
  the request does not define) is asked for in the document's own word and keeps only values the document prints:
  `ExtractionWindowCall` empties the others, because the model fills them in even when told not to. `PrintedText`
  decides what is printed, as whole words and without a word that only names a number ("Order No. 4711").
- **`RecordExtractor.extract(schema, document, llm, llm_config, t, instructions=None, *, limiter=None, max_windows=None, row_terms=None, document_condition=None)`**
  returns a `DocumentExtractionResult` whose records carry `RecordProvenance`. `instructions` is the filter ("only
  hardware"); filters never become fields. The document must be loaded whole. Windows run side by side under the
  caller's `limiter` (one by one without). With `max_windows` a longer document is read in part: `WindowSelection` keeps
  the opening and the windows richest in `row_terms` (a pattern from a model, matched with a timeout), spreads the rest,
  and the result is marked `partial`; `RecordMerger` merges only records of adjacent windows. With `instructions`, the
  schema gains the reserved field `RecordSchema.MATCH_FIELD` (`record_match`, "yes", "unsure" or "no"), named in the
  prompt's rules, so borderline records are kept and marked rather than dropped, and `ExtractionWindowCall` drops the
  "no" ones a model listed anyway; it is ignored by the empty-record check and the merger's comparison.
- **Windowing:** a document larger than the budget is split into overlapping windows, sized by the input window *and*
  half the output limit, because the records come back as JSON. Windows break at line ends, so a table row is never cut.
  `RecordMerger` drops overlap copies between adjacent windows only. Every later window is also shown the document's
  opening (`DOCUMENT_OPENING_TOKENS`, at most half a window), so header values such as an invoice number reach records
  far below the header. Dense table rows can still yield more JSON than the output limit: an answer cut off there (JSON
  ending mid-value) is extracted again in halves, down to `MIN_WINDOW_TOKENS`, and every later text of the document as
  long as one already cut off is halved before it is sent.
- **Document condition:** with `document_condition` ("only contracts with Hooli"), window 0 runs first and alone with a
  records model whose first field is `DocumentMatch` (`verdict` "yes" / "no" / "unsure", `reason`); the prompt's
  condition block and rule appear only then, so without a condition the prompt is main's (pinned by
  `tests/unit/fixtures/`). Only a stated contradicting fact gives "no": the document is then
  `DocumentExtractionResult.skipped_by` (no records, `skipped`, never `failed`) and its other windows are not read.
  "yes" and "unsure" read the other windows side by side as before, without the condition, and the result carries the
  `document_match`. Each verdict is set on the current span (`extraction.document.path`,
  `extraction.document_condition.verdict`, `.reason`) and logged, so false skips can be sampled later. ADR
  `2026_11_18_document_condition_judged_in_the_first_extraction_window`.
- **VAT rates:** `VatRateCheck` recognises a VAT rate column by its name (`vat_rate`) and empties a rate in it that the
  document does not label as tax (MWST, USt, VAT, TVA, IVA) in its line, cell, column or the cell beside it. It runs on
  every model answer before overlapping windows are merged, because a wrong rate in one window would keep the line
  twice. The number of emptied rates is set on the current span (`extraction.vat_rate.emptied`) and logged. Do not add a
  flag for it to `RecordField`: one more property there makes gemma-4-31B-it stall in strict structured output. Without
  the check models read a discount as VAT. The whole document counts, because the rate of a line often stands only in
  the totals. The prompt forbids calculating a tax rate or amount. "Price excl. VAT" or "incl. VAT" is a note on a price
  and labels no rate. Excel stores 8.1 % as 0.081, so a fraction in a table also counts as its percentage.
- **Dollars:** `DollarCurrencyCheck` checks a USD or bare `$` in a currency column (by its name) against the whole
  document, because models answer USD for most of them. Canadian tax charged with a rate or amount (HST, TVQ, or GST at
  5 % beside a Canadian address or PST) makes it CAD; USD stays where the document prints it (`USD`, `US$`, `US funds`)
  or shows a US address; otherwise it becomes `$`, never a guessed code. Any other code the model gave is kept. A
  Canadian address alone, a tax registration number or a printed "CAD" settle nothing: the address may be the
  customer's, a Canadian vendor may bill in US dollars, and CAD is also a product. One verdict covers the document, so a
  list mixing a taxed Canadian receipt and a US one without a recognisable address gives CAD for both. Runs beside
  `VatRateCheck`; the span gets `extraction.dollar_currency.changed`. The table figures keep `$` apart from USD
  (`TableUnitColumns`).
- **Failure:** malformed output fails that document as a whole with a `failure_reason`, never with a partial list.
  Infrastructure errors still raise.

`ExtractedTableMarkup.wrap(table, rows)` marks a table an agent answered with, and `condensed(text)` replaces every
marked table with one line. Chat clients send earlier answers back with each message, so the API (`ChatService`), the
OpenWebUI pipe and the agents condense them before a table of hundreds of rows rides on every later event.

Keep the schema model and the extraction model separate parameters. Each model is consistent with itself across runs,
but models disagree with each other on names and types, so the schema model decides what a table looks like. `page`
stays `None`: MinerU and Document Intelligence text carries `<!-- PageBreak -->` markers since #2046, but records are
not mapped back to them yet.

`document/classification/` assigns a document one type from a closed set and reads that type's attributes (#2346, ADR
`2026_11_13_closed_document_types_and_attributes_at_ingestion`). **`DocumentClassifier.classify(text, title, llm)`**
makes one structured-output call on `DocumentOpeningText.of(text)` (first two pages capped at 8,000 characters, at most
two excerpts each of term, notice, court and signing-date clauses from the middle, plus the last 1,500 of the rest) and
returns a `DocumentClassification` whose `to_metadata()` is what ingestion stores:

- **`DocumentTypeCatalog` is the only list.** Types (16 since #2485: `invoice`, `credit_note`, `offer`, `order`,
  `delivery_note`, `receipt`, `account_statement`, `payment_reminder`, `contract`, `service_level_agreement`, `letter`,
  `report`, `documentation`, `policy`, `email_thread`, `other`), shared attributes, which apply to which type and
  per-type meanings (only where a type's differs: the prompt names types sharing a meaning together, so keep overrides
  that merely restate the general meaning out); the prompt, `metadata_keys()` (every stored key, for exclusion lists,
  frontmatter reservation and filters) and `value_keys()` come from it. `DocumentClassificationAnswer` must have one
  field per non-derived attribute; a catalog test checks it. The evaluation (`tests/evaluation/`, one synthetic YAML per
  type, at least 8 documents each) measures recall and precision per type and wrong-plus-guessed values per type and
  attribute.
- **The model copies, code reads.** `DocumentValueNormalizer` drops copied text that `RawValueLocator` cannot find in
  the whole document (both it and `DateTextParser` read MinerU's inline LaTeX as the text it stands for, so a copy "1er
  janvier 2003" is found in a document ingested before MinerU's output was rewritten), stores no attribute the type
  lacks, and reads dates (`DateTextParser`; a slash date both orders allow only in the order `SlashDateOrder` the
  normaliser settles from the document's unambiguous slash dates, else day first unless the currency is USD, a bare `$`
  or unknown), periods (for contract and SLA terms only, `PeriodTextParser.stated_ends`: a single date in the same
  sentence next to "ab", "in Kraft" or "from", or in a term "auf unbestimmte Zeit", is only the start, next to "endet",
  "bis" or "until" only the end), amounts (Swiss, EU and English separators), currencies (a bare `$` stays unread) and
  tax IDs (a Swiss UID must pass its check digit). Names (issuer, recipient, a thread's participants) lose any e-mail
  address copied with them; a bare address is stored empty. `document_parties` is derived from issuer, recipient and
  participants, and a type lists it when it has any of them. Each attribute keeps its copy under `<key>_raw`, dates
  their `<key>_precision`, and an unreadable copy has an empty value.
- **Versions, at the narrowest level.** Each re-classified document costs a model call, so raise only what a change
  needs. A type's `DocumentTypeDefinition.version` when only its documents could be classified differently, and
  `OTHER`'s when a type is added or narrowed: only `other` documents can move into the new one.
  `DocumentTypeCatalog.VERSION` when any document could, such as a shared attribute's meaning or the prompt's rules.
  `DocumentValueNormalizer.VERSION` when a parser reads stored copies differently, which needs no model.
  `DocumentTypeCatalog.needs_classification` holds the rule the backfill applies.
- **Separate from record fields.** The keys are kept out of embedded text like frontmatter keys, so
  `IngestedNode.from_llama_index_node` takes them into `document_classification` before it builds `record_fields`.
  `KnowledgeDocumentSummary` lists `document_type`, `document_types` and `document_attributes` (values without copies).
- **Filterable on every database.** `narrow_retrievers` accepts `DocumentTypeCatalog.filter_keys()` (types and values,
  never the `_raw` copies) without a retriever listing them in `allowed_metadata_filter_fields`.
- **Backfill primitives** (used by the pipeline's backfill, #2483): `BucketEntity.request_classification` /
  `get_classification_requested_buckets` / `clear_classification_request` / `fail_classification_request` (the request
  is a naive-UTC millisecond time, so a run clears or gives up only the one it served; a given-up request is kept as
  `classification_failed_at` until the next request); `RefDoc.list_classification_states` (metadata and exclusions, no
  text), `RefDoc.text_of(…, content_hash)` and `RefDoc.set_classification` (one atomic `$set` + `$addToSet`, only while
  the content hash matches); `PartitionAwareMilvusVectorStore.rewrite_document_metadata` (patches dynamic keys and
  `_node_content` of the nodes of one content hash, returns their ids per partition, nothing embedded again);
  `DocumentClassification.renormalized` (kept copies, current parser, no model).
- **The synthetic evaluation sample is kept from yamlfix** (`tests/evaluation/synthetic/`, excluded in the root
  `format-yaml` target and the YAML edit hook): yamlfix deletes the blank lines inside its literal text blocks, which
  would change the documents the classifier is measured on.

`AgentMemory` takes an optional `llm_model_name` for extraction and reconciliation, falling back to `MEM0_LLM_NAME`
(issue #1590). The fallback is a deployment setting rather than a sibling config field, which is why nothing resolves it
on the config: an unconfigured profile reports `None` and `Mem0Settings.get_config(llm_name=...)` supplies the default.
`AgentConfig.memory_llm_model_name` is the platform-owned hook the dispatcher reads — it returns `None` on the base and
a blueprint offering a picker overrides it. Embedding and reranking stay global: memories written with one embedding
model cannot be searched with another. Only inferring writes run a model, so `MemoryAdded.llm_model_name` and the store
events report `None` for organization memory, which stores its text verbatim.

## Jira (`jira/`)

Read-only Jira access for agents (#1951), Jira Cloud and Jira Data Center alike. Like `imap/` and `mcp/`, it reads no
agent configuration: the agent embeds the group and passes it in.

- **`JiraConnectionConfig`** is a `StepConfig` with `base_url`, `deployment` (`cloud` | `data_center`), `email` (Cloud
  only) and `api_token` (a `Password`, so it is stored encrypted like every other secret field, #1587). A step receives
  it by its exact type, so a profile holds one Jira group. `page_size`, `request_timeout_seconds` and `max_tickets` are
  deployment-fixed: absent from the form, but bounded in the schema because a direct API save can set them. Cross-field
  rules (Cloud needs an e-mail) are `problems()`, checked when a search starts, never a validator.
- **`JiraTicketSearch.find_tickets(connection, project_keys, clauses)`** returns every matching `JiraTicket` (key, url,
  type, status, summary, markdown description, labels, components, fix versions), sorted by project and number. Each
  clause is parenthesised and ANDed after `project in (…)`. A value taken from a chat message goes through
  `JiraJql.string_literal()`, or it can widen the query.
- **`JiraTicketSearch.find_versions(connection, project_keys)`** lists every `JiraVersion` (id, name, project, released,
  archived, start and release date, description, `is_overdue(today)`) after the same checks. Versions belong to a
  project, so one name can be two versions; search a release with `JiraJql.fix_version_clause(versions)`, which matches
  by id (`fixVersion in (10200, 10305)`), rather than by a quoted name.
- **`JiraTicketSearch.session(connection, project_keys)`** is the async context both wrap: one `JiraSearchSession`
  signed in and with its projects checked once, for `versions()`, `check(clauses)` (validates, never searches; returns
  the composed JQL) and `tickets(clauses)`. Use it when a clause is corrected in a loop: clauses Jira accepted are
  cached by their stripped text, so a correction asks only about what changed. `projects` holds the keys;
  `project_details` holds each project as a `JiraProject` (key, Jira name, listed issue types, empty when Jira lists
  none), taken from the visibility check at no extra request. `first_missing_ticket(keys)` returns the first key, in the
  caller's order, that names no ticket the account may read, or `None`: one `GET issue` per key, decided by the status
  alone (403 and 404 alike), since Jira's validation words it in the account's language. Keys are asked
  `TICKETS_ASKED_AT_ONCE` (5) at a time, asking stops at the first group with a missing key, and every answer is cached
  for the session, so a correction naming the same keys asks nothing again; a failing request is raised as itself, not
  as an `ExceptionGroup`.
- **The session also reads what a question needs, and no more** (private#598), for an agent that lets code count:
  - `overviews(clauses, fields, *, limit, keys=None, changes=None, ranked=False)` returns `JiraTicketOverview`s holding
    just the `JiraTicketField`s asked for. **Reading a field that was not loaded raises `LookupError`**, no `JiraError`,
    so it is never counted as "none". Never store one as JSON: a title that looks like a date comes back as one.
    `description` is the raw text, since rendering doubles the time of a search. `changes` (a field or `"any"`) adds
    each ticket's `JiraHistoryEntry` items, newest first and without `Rank`. `keys` narrows the scope; keys that do not
    exist are dropped. `parent` is a `JiraRelatedTicket` the search returns by itself; its `level` is 1 for an epic, 0
    for the parent of a sub-task, and None on Data Center, where only sub-tasks have a parent.
  - **`ranked=True` is the backlog order.** Only Jira knows it, so it sorts (`ORDER BY Rank ASC, key ASC`, the key
    keeping pages stable) and the list is not sorted again. The sorted query is validated once more; a Jira without that
    order raises `JiraInvalidQueryError` with `only_backlog_order`. Every other search stays ordered by id.
  - `people_named(name)` asks Jira's people search, because JQL answers an unknown or a partial name with zero tickets
    and no error. Jira returns everyone who shares one word, so `JiraPerson.matches` keeps those with every word, whole:
    "Jan" is not "Jana". Active accounts only, of any project; without the permission "Browse users and groups" the list
    is empty. The second value says whether the list was cut off (`JiraClient.MOST_PEOPLE`).
  - `details(keys, clauses, include)` returns `JiraTicketDetails` for the keys within the scope. A `JiraTicketPart` not
    asked for is `None`, and the counts say how much there is; fewer `comments` than `comment_count` means that some
    could not be read. Comments include internal and restricted ones, unlike in the pipeline: whoever may use the agent
    sees what its account sees. Related tickets of other projects carry only what Jira embeds and are never requested.
    An epic's tickets are searched within the scope, on Cloud only.
  - `picture(ticket, attachment_id)` reads only an attachment of that ticket which the text that was read shows
    (`JiraPictureError` otherwise): PNG, JPEG, GIF or WebP up to 5 MB, from Jira's own host, without a redirect.
  - `statuses()` is asked for once per session. `time_zone` is the zone of the account's profile, in which all times
    above are; an offset taken from one date would be an hour off half of the year. `account_id` is the stable id of the
    signed-in account (`accountId`, on Data Center the user key), known without a request, to notice that a connection
    now uses another account. Compare it, never log or show it. `site` is where the tickets are, with a Data Center
    context path, as Jira gives it in its answer about a project (`self`), or None if it gives none.
- **Sprints, story points and other custom fields come from the tickets; no board is ever asked** (private#598).
  - `custom_fields()` is Jira's field list, asked for once per session and only when called: a `JiraCustomField` per
    field that is shared or belongs to one of the projects (`project` holds the key; only Cloud says so, so on Data
    Center fields of other projects are in the list). `name` follows the language of the account and a name can exist
    twice: find a field with `is_called` (shown name, stored name, `customfield_N`, `cf[N]`) and always write `jql`
    (`cf[N]`) into a query. `searchable` is false for a field no query can use.
  - `kind` decides what a value is read as (`JiraCustomFieldKind`); `None` means it cannot be read. It follows from the
    form Jira declares for the values, so an app's plain number works too. A sprint field is known by its type
    `gh-sprint`, and Data Center's Epic Link is text, the key. Numbers are `Decimal`, so sums are exact.
  - `overviews` and `details` take `custom_fields=[…]`; read a value with `overview.custom_value(field)`, which raises
    `LookupError` when it was not loaded. An empty value also stands for a field the ticket's project does not use. A
    value that does not fit the kind never counts as empty: `custom_value` raises `JiraMalformedAnswerError` for that
    field of that ticket only, and `is_readable(field)` tells a caller that just shows it.
  - `JiraSprint` (id, name, state, start, end, completed, goal) reads Cloud's object and Data Center's text
    `…Sprint@1f[id=7,…]`, in which nothing is escaped: the first place of a key counts, also when a name or goal holds
    text like one, and an unknown key is dropped unless it follows a name or goal. A ticket keeps every sprint it was
    in, not in the order of time. The text form is simulated in tests only.
- **A change history is whole or the read fails.** Cloud's search cuts it short, so `JiraClient.histories` uses
  `POST changelog/bulkfetch` (1,000 tickets per request) and puts an entry split over two pages together by its id. Data
  Center has no such endpoint: the history comes with the search (`for_histories`), is compared with Jira's `total`, and
  is otherwise read ticket by ticket. Ids are not in the order of time; sort by `created`. **The Data Center side of the
  reads above is checked against its API description only, not against a server.**
- **Each clause is validated alone, then combined** (igs#28). Parentheses do not stop a clause that closes them itself:
  `issuetype = Bug) OR (labels = internal` combined is valid JQL that reads every project and skips every other clause.
  `check` strips each clause once (that text is checked, sent, cached and composed), runs `JiraJql.structure_problems`
  (quote-aware, `\` escapes everywhere: balanced parentheses, closed strings, no `ORDER BY` across any whitespace), then
  Jira on each non-empty clause, then Jira on the composed query. `JiraInvalidQueryError.clause_index` is the first
  failing clause in the caller's order at the first stage that failed, `None` when only the combination fails; pass an
  admin's filter first and a model's condition second to tell them apart.
- **`JiraClient.jql_problems(queries) -> list[list[str]]`** answers per query, in order. Cloud sends **one query per**
  `jql/parse?validation=strict` request, since Jira promises neither the order of its results nor an unchanged echo, so
  results of several in one request could be read as another query's: the spec requires only `query` in each, so a
  missing `errors` means valid, a present one must be a list of strings, the answer must hold exactly one result, and a
  differing echoed `query` only logs a warning. Data Center counts each with `search?maxResults=0`: 400 gives the
  problems, a 200 must carry an int `total`. Anything else raises `JiraMalformedAnswerError`, as do HTML instead of JSON
  (with the URL / sign-in / proxy hint) and a ticket outside the configured projects. Blank queries are never sent.
- **Errors are typed and English**, so the agent words them in the user's language. `JiraConfigurationError` (a missing
  value, an internal host, a URL without Jira's REST API behind it), `JiraAuthenticationError`,
  `JiraProjectNotFoundError` (unknown, invisible or renamed), `JiraInvalidQueryError` (Jira's own text, e.g. an unknown
  fix version), `JiraMalformedAnswerError`, `JiraTooManyTicketsError` and `JiraRequestError` all derive from
  `JiraError`. None of their messages carries the token or the query string. The checks run in that order
  (configuration, host, `/myself`, each project, each clause, the query), so each mistake surfaces as itself. Jira's
  text in `problems` can reveal values from any project the account sees: show it to a model or the log, never the chat,
  and give an agent a dedicated Jira account that sees only its projects.

Rules, each guarding a failure that would otherwise be silent:

- **REST v2 only**, with `expand=renderedFields`; descriptions are converted by `JiraHtml`, which the pipeline shares.
  v3 returns rich text as JSON (ADF).
- **Cloud answers an invalid query with zero tickets**, so it is checked first with
  `POST /rest/api/3/jql/parse?validation=strict`; Data Center's search answers 400 itself.
- **Data Center pages by offset, not by `id > N`.** Its `ORDER BY id` sorts by key, so a keyset skips the tickets of
  every project but the first (found live on 11.3: 149 counted, 134 returned). Offsets past 10,000 fail with OpenSearch,
  and `max_tickets` (≤ 10,000) keeps a read below that. Cloud pages by `nextPageToken` and stops only at Jira's end
  marker or without a token: an empty page with a token goes on, and `isLast: false` without a token fails. Neither
  stops on a short page. A repeated issue, or Data Center returning fewer than it counted, fails the search. In backlog
  order a repeated issue means that someone moved it between two pages, and the error says that.
- **Retries are bounded**: 429, 502, 503, 504 and refused connections, at most four attempts, honouring `Retry-After`
  (seconds or a date). A wait over 30 s fails at once instead of stalling the chat; read timeouts are not retried.
- **No redirects, and only public hosts.** `PublicHostGuard` (`network/`) runs before the first request; an operator
  allows an internal Jira with `JIRA_ALLOWED_PRIVATE_HOSTS` (`JiraSettings`), which the `jira_agent` container receives
  (`.env.dev`: `localhost`, `.env.prod`: empty).
- **Classic API tokens only on Cloud.** Scoped tokens and service accounts answer only at
  `api.atlassian.com/ex/jira/{cloudId}`, which the ticket links would then point at too.

Tests: `tests/unit/fake_jira.py` serves both editions through `httpx.MockTransport`, comments, histories, people, links
and pictures included; `tests/unit/recorded/` holds real search hits from Cloud and Data Center 11.3 (site names
replaced). `tests/integration/test_jira_live.py` checks the acceptance criteria against sites seeded with
`packages/pipeline/playground/jira_seed` (`JIRA_LIVE_ENV_FILES`).

## FastAPI Controllers

**Controller**: Abstract base class for all API endpoints.

- `base_route`: URL prefix string
- `auth`: injected `AuthHandler` dependency
- `user_with_permission(template)`: returns FastAPI `Depends` that checks permissions
- Automatic OTEL span enrichment with user/service/request context
- `mount(app)`: attaches router to FastAPI application

**HealthController**: Standard health check endpoints at `/health`.

## Testing

**Location**: Tests are colocated with the source code they test (e.g., `events/test_events.py`,
`auth/dependencies/TokenAuthHandler/test/`). No separate top-level `tests/` directory.

**Utilities**:

- `db_isolation`: REQUIRED. Every package's top-level `conftest.py` must import `swiss_ai_hub.core.testing.db_isolation`
  BEFORE any other `swiss_ai_hub.*` import. The module sets `AIHUB_MONGO_MAIN_DB_NAME=aihub_test` at import time so all
  `AIHubSettings()` instances resolve to the test DB (never the dev/prod `aihub` DB), and registers a session-autouse
  fixture that drops the test DB at session start. Failing to import this first means tests silently hit the dev
  database.
- `beanie_isolation`: tests of Beanie documents (the entities ported from MongoEngine, #1634). Opt a test in with
  `@pytest.mark.beanie`, or a whole module with `pytestmark = pytest.mark.beanie`. The test then runs on
  pytest-asyncio's session loop, where one `AsyncMongoClient` is initialised against the test DB, and every collection
  in `beanie_document_models` (session fixture in the package's `conftest.py`) is emptied before it. Add a ported
  document to that list. Unmarked tests keep their own loop, and an unmarked test that touches a Beanie document fails
  with `Cannot use AsyncMongoClient in different event loop`. Not usable from `@async_test` steps, whose `asyncio.run()`
  always makes a new loop. A package that opts in copies the core `conftest.py` wiring: the fixture imports, the
  `pytest_pycollect_makeitem` hook, the `beanie` marker and its own `beanie_document_models`.
- `@async_test`: Decorator for async pytest-bdd step functions (wraps with `asyncio.run()`)
- `fake_user()`: Creates a mock `UserIdentity` for tests (uses constants in `auth_utils/test_identity.py`)
- `ASGIAdapter`: ASGI adapter for testing FastAPI routes without a running server
- User/role mocks in `auth_utils/user_mocks.py`, `role_mocks.py`
- OAuth2 test utils in `auth_utils/oauth2_utils/`

**Run tests**: `make test` (from scope directory)

## Scope Responsibility

**Add code here when**:

- Used by 2+ services
- Core infrastructure (auth, events, config, settings, testing)
- Shared abstractions (base classes, interfaces, utilities)

**Do NOT add**:

- Service-specific business logic → `packages/agent`, `packages/process`, `packages/pipeline`, `packages/api`
- Single-use implementations
- Agent/process-specific events (create them in the respective scope, not here)

## Essential Files

**Event system**:

- `core/events/base_event.py` — event foundation (auto-registry, deserialization, API input)
- `core/events/agent/control/control_event.py` — workflow control base
- `core/events/agent/display/display_event.py` — UI observability base
- `core/events/agent/control_and_display_event.py` — dual-purpose base
- `core/events/agent/semantic/semantic_event.py` — OpenInference tracing base
- `core/events/process/process_event.py` — process orchestration base

**Form system**:

- `core/form/form.py` — form duality system
- `core/form/base/prime_vue_element.py` — form element base
- `core/form/elements/` — 30 form elements

**Workflow engine**:

- `core/workflow/dispatchable_workflow.py` — workflow base class
- `core/dispatcher/base_dispatcher.py` — event orchestration
- `core/topics/topic.py` — NATS subject parsing
- `core/topic_managers/agents/agent_topic_manager.py` — subject builders
- `core/publishers/js_publisher.py` — durable event publishing
- `core/rpc/agent_config_client.py` — config RPC

**Auth and identity**:

- `core/auth/access/access_checker.py` — permission engine
- `core/auth/dependencies/auth_handler.py` — auth handler base
- `core/auth/identity/user_identity.py` — user identity model

**Config and i18n**:

- `core/agents/agent_config.py` — agent config with form duality
- `core/processes/process_config.py` — process config with form duality
- `core/ingestors/ingestor_config.py` — ingestor config with form duality (knowledge database creation form)
- `core/form/config_specs.py` — the announced schema all three are validated against
- `core/i18n/locale_string.py` — multi-language strings

**Infrastructure**:

- `core/infrastructure/api/ai_hub_settings.py` — core settings
- `core/infrastructure/opentelemetry/tracing/smart_tracer.py` — tracing
- `core/displayers/event_displayer.py` — UI event emission
