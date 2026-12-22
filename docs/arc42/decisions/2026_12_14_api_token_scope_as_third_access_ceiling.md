# API Token Scope as a Third Access Ceiling

## Context

`AccessChecker` decides every permission in two tiers: the roles a user holds in the acting tenant, capped by the
tenant's own access rules (ADR `2025_12_25_local_role_management`). The result is the lower of the two levels.

An API token a user issues acts with all of its owner's access. Issue #2651 lets the owner limit a token to chosen
agents and knowledge, so a script for one chatbot cannot read the owner's other agents, knowledge or chats. ADR
`2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass` already took the sysadmin bypass away from such tokens.
This ADR decides how the limit is expressed, where it is enforced, how it is stored and who may create tokens.

Most routes ask `Controller.user_with_permission`, which builds an `AccessChecker` from the identity. Some reach data in
other ways:

- `Controller.authenticated_user()` routes, such as incidents, my tenants, my account and branding, check no rule.
- Threads are read and written by membership (`ThreadAccess`, `ChatService.existing_thread_of`), and the thread routes
  only ask for the broad `aihub.user.?>`.
- The `/events/ws` WebSocket streams every display event of the user's threads.
- A post on the agent routes or the OpenAI-compatible route answers with every event of the run's display. A sub-agent
  the run delegates to shares that display by default.

## Decision Drivers

- **A scope is only a limit.** It can lower what the owner and the tenant allow, never raise it.
- **One grammar.** Owners already write access rules for roles; a scope should be written the same way and checked by
  the same matcher.
- **Full access is today's behaviour.** A token limited to `aihub.admin.>` must behave as an unlimited one, so existing
  tokens can be given that scope without any visible change.
- **No side door.** A route that skips the role check must not let a scoped token past its scope.
- **Agent runs are out of scope.** Applying a token's scope inside a run is a separate issue (#2653), decided in ADR
  `2026_12_15_token_scope_travels_into_agent_runs`.

## Decision

**A token's scope is a list of access rules in the role grammar, carried as `UserIdentity.token_scope` and applied by
`AccessChecker` as a third tier. The result is the lowest of tenant, roles and scope.** `None` means the credential is
not limited, which is the case for logins, OpenWebUI's signed headers and the static superuser token.

- **The scope covers the service gate too.** A scope must hold `aihub.user.service.<service>` for each service the token
  is used on, as a role must. A token for one agent holds `aihub.user.service.agent` and
  `aihub.user.agent.<class>.<id>`, plus `aihub.user.service.openai` for the OpenAI-compatible route. A token for one
  knowledge database holds `aihub.user.service.knowledge` and `aihub.user.knowledge.<database>.>`.
- **Routes that skip the role check still need the service rule in the scope.** `authenticated_user()` refuses a scoped
  token whose scope lacks `aihub.user.service.<controller's service>`, with `403`.
- **A thread lies within a scope only when all its agents do.** Reading a thread shows what each of its agents said, so
  a member's scoped token may read, post into and change a thread only if the scope covers every agent of it: those
  stored on the thread and every agent with an event in it. The stored list alone is not enough, because a chat that
  switches agents keeps only its first one there and sub-agents never appear in it. It also reads the stored thread, not
  the thread DTO, which leaves out agents whose configuration cannot be loaded. A thread a process generated is still
  reached through the process rule. A scope that reaches every agent, as full access does, skips the event lookup. The
  members' own messages are events of the `UserAgent`, under the member's id; it names a person, not an agent, so it is
  left out.
- **The same rule decides what a scoped token lists.** Thread listings, including an agent's threads, drop the threads
  outside the scope.
- **The WebSocket checks each event.** It refuses a scoped token without `aihub.user.service.event` (close code `4003`)
  and sends a scoped connection an event only when the agent that emitted it and every agent stored on or speaking in
  its thread lie within the scope, the rule thread reads apply. The sender looks the speakers up only while a member of
  the thread has a connection whose scope leaves out some agent, caches them per thread for 60 seconds, and adds each
  event's own agent to them, also while no such connection is open, so an agent that starts speaking holds back the
  thread's later events as well as its own.
- **A run's response checks each event too.** The agent routes' stream and JSON answers and the chat completions drop an
  event whose agent lies outside the scope, as the WebSocket does; the members' own messages pass. The run itself goes
  on: keeping an agent outside the scope from running at all is for #2653, decided in ADR
  `2026_12_15_token_scope_travels_into_agent_runs`.
- **A scoped token cannot bring an agent outside its scope into a thread**, neither by creating the thread nor by adding
  the agent.
- **The scope stays in the API.** `token_scope` is excluded from serialization, so the identity that rides into a run's
  `StartEvent` carries no scope until #2653 decides how runs apply it. Superseded by ADR
  `2026_12_15_token_scope_travels_into_agent_runs`: the scope now rides into runs.
- **The scope is stored on the token.** `BearerToken.scope` defaults to `["aihub.admin.>"]`, and a row from before
  scopes loads with that default, so existing tokens keep working without a migration and are listed with full access.
  Model rules are normalized on creation as role rules are. The static superuser token ignores any scope on its row.
- **Only an unlimited credential creates tokens.** A login or a full-access token may create a token of any scope. A
  scoped token is refused with `403`: the new token would be held only to its owner, so a leaked narrow token could
  otherwise create a wider one. A scoped token whose scope holds `aihub.user.service.token` may still list and revoke
  its owner's tokens.

## Considered Alternatives

### Rejected: resource-only scopes with the service gate left to the roles

The scope would name only agents and databases, and the service gate would ignore it. Routes that check nothing but the
service would then be open to every scoped token: incidents, notifications, the token routes and every listing behind a
broad `aihub.user.?>` template. Each would need a hand-written exception, which is the kind of side door the scope
exists to close.

### Rejected: a separate scope model with its own checks

A dedicated list of agent and database ids would need its own matcher, its own checks at every route and its own editor,
and could not express what roles already can, such as all instances of one agent class.

### Rejected: letting a scoped token create tokens within its own scope

The new token's scope would have to be proven no wider than the creating token's. Deciding whether one set of wildcard
rules contains another is not something the matcher does, and an error there would let a leaked token widen itself.
Creating tokens is rare enough to require a login or a full-access token.

### Rejected: a thread within scope when any of its agents is

A thread shared between an agent in scope and one outside would then show the second agent's messages to a token meant
for the first.

## Consequences

### Positive

- Every route built on `user_with_permission` or `AccessChecker.from_user` applies the scope with no change of its own.
- A scope is written, validated and matched like any role, and `aihub.admin.>` behaves as no scope.

### Trade-offs

- A scoped token needs service rules in its scope, which an owner writing one by hand can forget. The picker in #2652 is
  to add them.
- Services that hold only the user's own data, such as notifications, incidents, my tenants and my account, are reached
  as a whole once their service rule is in the scope.
- A token whose scope holds `aihub.user.service.token` can revoke every token of its owner, full-access ones included,
  so if it leaks it can cut off the owner's other scripts. A scope without that rule keeps the token off the token
  routes altogether.
- A narrow scope costs an aggregation over a thread's events on every thread read, over the events of all the owner's
  threads on every listing, and, while a narrowly scoped WebSocket is open, over each active thread's events once a
  minute. A scope that reaches every agent, such as full access, skips all three. The lookups run in a worker thread, as
  every MongoEngine read in the API must, and a listing checks each distinct agent once. Should listings grow slow for
  heavy users, the thread document could keep its speakers as events are persisted, turning the aggregation into a
  projection.
- A token scoped to an agent that delegates to sub-agents needs the sub-agents in its scope to read that agent's
  threads.
- The WebSocket sender caches a thread's stored agents with its users for 60 seconds. An agent added to the thread in
  that minute, which has not spoken yet, does not hold back the thread's events until the cache expires.
- The sender's caches hold 128 threads. Beyond that, an evicted thread's speakers are looked up again from the stored
  events, which may not hold an agent that has just spoken yet. Until that agent speaks again or the thread is looked up
  afresh, the thread's other events reach a scoped connection; its own events never do, since each event's own agent is
  checked every time.
- A sub-agent outside the scope that asks the user a question is dropped from the response like its other events, so the
  response waits until the delegating run gives up on it.

### Related Decisions

- `2025_12_25_local_role_management`: the role and tenant tiers this ADR adds a third to.
- `2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass`: user-issued tokens are already held to their owner's
  tenant roles.
- `2026_04_14_opaque_api_token_format`: the tokens that carry a scope.
- `2026_12_15_token_scope_travels_into_agent_runs`: carries the scope into the agent runs a token starts.
