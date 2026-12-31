# Agents Called as Tools Through Tool Families

## Context

Delegating to another agent was wired by hand: a blueprint named one agent in a step and waited for it (#2299). A model
in the tool loop could not decide to ask an agent, so a question about law reached the law RAG agent only if the user
picked that agent. The tool loop assumed every capability offers one tool with a name fixed in code, which cannot
express "one tool per agent the asking user may use", known only per run.

ADR `2026_11_27_in_the_loop_deadlines_and_delegation_answers_through_jetstream` made delegations durable and gave them
deadlines; this builds on it.

## Decision Drivers

- *One tool per agent, and per start event of a structured agent*, so the model reads each agent's name and description
  and calls it by name (#2299, #2300).
- *Inputs checked before anything is sent*: a structured agent is started only with inputs that fit what it publishes.
- *Only what the asking user may use*: online, permitted, admitted by the profile, never the asking agent itself.
- *The answer reaches the model, not the user*, and the user still sees that the agent works.
- *No change for blueprints and tools that do not use it.*

## Decision

- **Tool families.** A capability with `tool_family = True` owns every tool named `{tool_name}__{member}`. It returns
  its members per run from `tool_definitions(context)` (async) and each member's label and approval policy from
  `member_options(name, run_context)`. `ToolSet.owner/offers/family_of/options_in_run` resolve members; disabling the
  family or an approval rule on it applies to every member. Static tools are unchanged.
- **`AgentTools`** (`ask_agent`) is such a family. Per run it asks the API for the online profiles over NATS
  request/reply (`CallableAgentsClient` → `CallableAgentsResponder`, `aihub.rpc.callable_agents.agent`), keeps the ones
  the run's `AccessChecker` allows, the profile admits (`AgentToolsConfig.only_listed`/`agents`) and that are not the
  caller, and records them in the run context (`OfferedAgents`). Calls resolve their agent from that record only, so the
  model cannot reach anything it was not offered. A run at `AgentToolsConfig.max_depth` (2) of a delegation chain is
  offered none; the limit is the deployment's, not a profile's, since each profile in a chain checks only its own.
- **Structured agents.** A conversational agent is one tool, `ask_agent__{profile}_{hash}`, taking a message. Every
  other start event an agent announces is a tool of its own, `ask_agent__{profile}__{event}_{hash}`, whose parameters
  are the event's `api_input_schema`: the schema the API's start endpoints use, which already leaves out what a server
  fills in (event id, user, locale, delegation). Not offered: chat messages (the message tool covers them),
  `CronStartEvent` (no inputs) and events whose API input the event converts itself (a field shaped differently in
  `api_input_schema` than in `event_schema`, such as files sent inline), which a model cannot produce. The model's
  arguments are checked against the schema (`ResponseSchemaValidator`, the same bounded jsonschema check structured
  answers use); a mismatch returns an error naming the fields and nothing is sent. The event is rebuilt by name from the
  arguments the schema names (`AgentToolStart`), as the API rebuilds its callers' events: the asking agent rarely has
  the asked agent's class, and the asked agent deserialises its own. `StartEvent` declares `user` and `locale`, so every
  start event carries a typed user however it was started.
- **A tool name always means one target.** The hash is the first 8 hex characters of the SHA-256 of the agent's class,
  profile id and event; the readable part before it is cut so the whole name stays within 64 characters. Approvals,
  declines and approval rules are stored under the tool name, so the name must not depend on what else a run offers: a
  profile id is unique only within its class, and an order-dependent suffix let a remembered approval for one agent pass
  to another agent with the same id in a later run. Two targets under one name stop the offer with an error. The
  approval dialog and the tool's description name the agent as `{profile name} ({class}/{id})`. The dialog for a typed
  start event lists every input it sends under that line (`ToolOptions.list_arguments`): such calls tend to act on
  things, so the user approves what is sent, not only where.
- **The call** is an `AgentInTheLoop` delegation with the asking user, on a thread and display of its own, the profile's
  `timeout_seconds`, and the `tool_call_id`. Its answer text (`StopEvent.answer_text()`), or for a typed stop event
  without one its own fields as JSON, failure or timeout becomes the tool result; the run continues either way.
- **The user sees the steps.** A run delegated with a `tool_call_id` publishes a `DelegatedProgressEvent` per step into
  the caller's display. The OpenWebUI pipe shows each as a status and lists them above the answer in the tool's block.
  Such a run cannot ask the user anything: a HITL request ends it with an exception the caller receives.
- **A start nobody picked up by the deadline expires** (`Nats-TTL` on the start event; agent streams allow message
  TTLs), so an agent coming back online later does not run it for nobody. This replaces pinging before a call (#587,
  closed).
- **The Universal Agent offers it behind a profile setting** (`agent_tools`, a toggle group that starts off): every
  agent the asking user may use, or only those listed, each with an approval policy of its own and a default for the
  rest. A profile without the setting offers no agents, so stored profiles are unchanged. Other blueprints adopt it by
  adding `AgentToolFields` and `AgentTools` to their tool set.

## Consequences

- The API sends each online class's start events once, as `CallableStartEvent`s that carry an input schema only for an
  event a model can fill in. Sent per profile with both schemas, a catalogue of 20 classes with 25 profiles each passed
  the broker's 1 MB payload limit, and no agent would have been offered at all.
- At most 40 agent tools are offered, the profile's listed agents first, and a warning is logged when some are left out:
  every tool's schema is in each prompt, and providers refuse more than 128 tools in one request.
- A callee's error text never reaches the model, which could repeat hostnames or internals to the user; it is logged,
  and the model is told only that the agent failed.
- A start event sent to a stream that an older SDK created without message TTLs is sent again at once without one,
  rather than retried until the call fails.
- The start event's TTL also removes it from the callee's stream while a run that did start may still be working past
  the deadline. A callee replica starting in that window cannot replay it, and that run never finishes; its run context
  expires after 30 days. Accepted: the caller already answered with a timeout, so no user waits on it.
- Approval: a tool-loop rule naming one agent's tool (only through the API; the form offers the family) decides for it.
  Approvals remembered for a tool name never move to another agent, and a model repeating a name an earlier turn was
  offered reaches nothing once that agent is no longer offered. A rule on the whole `ask_agent` family meets the agent's
  own policy and the stricter applies, so neither the tool-loop approvals nor the agent setting can quietly loosen what
  the other asks for. A typed start event of an agent the profile does not list asks on every call: such events tend to
  act on things, and the asking model reads pages and files that could steer it into them.
- Every run lists the online profiles once over NATS (one MongoDB query per online class). A short cache in
  `CallableAgentsClient` is the place to add if that ever shows up in a profile.
- The API answers the catalogue for the whole deployment; the asking agent filters it by the user, as it does for
  knowledge. Every call is persisted as its `AgentInTheLoopRequestEvent` (caller, callee, user and tenant) and logged.
- A delegated run's start event may expire while the run still works past the caller's deadline; its answer is then
  dropped by the caller, as any late answer is.
- An agent that crashed after discovery last saw it is still offered, and a call to it ends at the deadline.
- A structured start event is validated against the JSON schema, not rebuilt as a Pydantic model: the caller does not
  need the event class, and the asked agent's own validation still runs when the event arrives.
- `playground/minimal_workflow/agent_tools_workflow` runs both kinds end to end on NATS and Valkey with a scripted
  model: discovery, access by role, profile listing, approval, a silent agent's deadline, typed inputs and results.

## Amendment 2026-12-16: tables handed back

An agent asked as a tool that answers with an extracted table used to hand back its answer text, a preview of at most
100 rows, so a calling model added up those rows and gave a part as the total. The asked run now puts a reference to
the stored table on its stop event (`StopEvent.handed_back_table`: the extraction id, the file, the summary, the sums
and a preview cut to 30 KB, since the answer text and the completion already carry the full one). The caller takes it
as if it had extracted the table itself: its model reads the summary, the sums and the first rows, its user sees the
preview and the file under the tool call, and `aggregate_extracted_table` computes over every row of the file, offered
to any profile that may ask agents.

- The reference names no one, so the stored file carries its owner: `ExtractionFileStore.put_table` writes the user
  and tenant as object metadata, and the caller takes the table only when they are the asking user's. Tables stored
  before this change have no owner and are never handed back; their answer text stands, as before.
- A table no longer in storage is reported as expired, so the model asks again rather than reading nothing.
- Only the Knowledge Extraction Agent hands back a table so far. A Universal Agent asked as a tool still answers with
  text.
