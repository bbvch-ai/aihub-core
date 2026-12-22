# API Token Scope Travels into Agent Runs

## Context

ADR `2026_12_14_api_token_scope_as_third_access_ceiling` made an API token's scope a third tier of `AccessChecker`, but
kept it in the API: `UserIdentity.token_scope` was excluded from serialization, so the user in a run's `StartEvent`
carried none. A token limited to one agent could start that agent, and the agent then searched every knowledge database
its profile names, called every agent it is configured to call, and read and stored its owner's memory. Issue #2653 asks
that a run stay within the scope of the token that started it.

Inside a run, the dispatcher stores the start event's user in `RunContext` and builds every step's `AccessChecker` from
it. Not every step consults that checker:

- RAG and namespace selection narrow retrieval to the user's access only when the profile sets
  `restrict_to_user_access`, which existing profiles leave off. `RetrievalAgent` never narrows.
- A step that delegates to another agent builds the delegated start event itself, with whatever user it chooses.
- Memory recall and storage check no rule.
- A personal schedule (#2656) checks its target agent against the scope when a token saves it, but stores no scope. At
  each due occurrence its owner is rebuilt from Keycloak and the tenant's roles, which know nothing of the token, so the
  run would act with everything the owner may use.
- RAG carries the previous turn's top grounding nodes into the next turn through the thread context. A node records its
  namespace, but not its database.

## Decision Drivers

- **A scope is only a limit, in a run too.** It lowers what a run does, never raises it, and a run without a scope
  behaves exactly as before.
- **No step can drop it.** A run another run delegates to is held to the same scope.
- **The API's rules.** Knowledge, agents and memory are checked against the rules their API routes check.
- **Visible.** The trace shows that a run is limited, and by what.

## Decision

**The scope rides with the run's user. `token_scope` is serialized with `UserIdentity`, so it travels in
`StartEvent.user` into `RunContext`, and every `AccessChecker` the dispatcher injects applies it.**

- **Full access is no scope.** `TokenAuthHandler` turns a scope that grants full access (`aihub.admin.>`) into `None`. A
  token without a chosen scope therefore starts runs indistinguishable from a login's, down to their events and traces.
- **Retrieval is narrowed by the scope, whatever the profile's setting.** `UserScopedRetrievers.narrowing_checker`
  returns the injected checker when the profile restricts retrieval to the user, and otherwise a checker of the scope
  alone (`AccessChecker.scope_only`). RAG, namespace selection and `RetrievalAgent` narrow by it. A profile that does
  not restrict retrieval to the user is still not narrowed to the user's own access; only the scope is new. Steps that
  already filtered by the injected checker apply the scope with no change: the knowledge and document tools, record and
  knowledge extraction, and the agents offered as tools.
- **A delegated run inherits the delegating run's user.** When the run has a scope, `trigger_agent_in_the_loop` puts the
  run's own user on the start event it publishes, in place of whatever user the step put there.
- **The delegate refuses a delegated start outside the scope.** Its dispatcher stores the delegation, then checks
  `AccessChecker.scope_permits_agent` before fetching the config. Outside the scope, it publishes an `ExceptionEvent`
  naming the agent; the teardown answers the delegating run with it as `AgentInTheLoopExceptionEvent`. Only delegated
  starts are checked: the API checks the starts a token makes itself, and the memory writer is reached without a
  delegation.
- **Memory follows the memory routes' rules.** A run recalls and stores the user's memory only when the scope permits
  `aihub.user.memory.user`, and recalls organization memory only when it permits `aihub.user.memory.organization`. The
  recall tool is offered only for memory the run may read.
- **Carried grounding nodes stay within the scope they were found under.** They are stored in one thread value together
  with that scope, and carried only into a turn with the same scope.
- **The trace shows the scope.** A run that owns its trace adds the tag `token-scoped` and the scope as `token_scope`
  metadata. Delegated runs appear inside their caller's trace.
- **A personal schedule keeps the scope of the token that last set its message.** `ScheduleEntity.token_scope` is set on
  create and on every edit, since an edit always sends the message again; a login and a full-access token set `None`.
  `ScheduleOwnerResolver` puts it on the owner it rebuilds for each due occurrence, so the occurrence's agent check and
  the whole run apply it. Resuming leaves it as it is: it does not change what the runs send.

Left out: the model a profile is configured with, web search and web fetch, the code sandbox, tools that use credentials
of their own, and a run identity for downstream services (#2121). System schedules start runs without a user, so without
a scope. A scope chosen per personal schedule in its editor, which ADR
`2026_12_14_personal_schedules_run_in_the_owners_name` (§5) leaves to this issue, is not part of this decision.

## Considered Alternatives

### Rejected: the scope as a run property beside the user

Like `RunAnonymisation`, the scope could travel as its own delegation header and run-context key. It would need its own
way into every `AccessChecker` and through every delegation, while the user already reaches both.

### Rejected: checking the delegation in the delegating step

Every step that delegates would have to check the target: the agent tools, expert RAG, namespace selection and email
grounding. One forgotten check would open the scope. The delegate's dispatcher sees every delegated start.

### Rejected: refusing personal schedules to scoped tokens

Simpler, but a token made to manage a user's schedules from a script would then need full access, which is what a scope
is there to avoid. Storing the scope costs one field, set on save and read by the resolver.

### Rejected: checking carried nodes against the scope by their bucket

A node's source names its storage bucket. Mapping a bucket to its database takes a lookup per node and parsing a URI
whose format differs between S3 and Azure storage, and a bucket created outside the API can have a database of another
name.

### Rejected: narrowing every profile to the user's access when the run has a scope

The issue asks for the scope on top of today's checks. Applying the user's own access to profiles that deliberately do
not restrict retrieval would change more than the scope does.

## Consequences

### Positive

- A run started with a token scoped to one agent and one knowledge database retrieves only from that database and calls
  no other agent, at any depth of delegation.
- Every step that scopes to the asking user applies the token's scope with no change of its own.
- Runs without a scope, including those of full-access tokens, behave and trace as before.
- A personal schedule a scoped token saved runs within that scope at every occurrence, however long after.

### Trade-offs

- A narrow scope must name the knowledge and memory an agent should use, and every sub-agent it calls. A scope naming
  only the agent leaves a RAG or retrieval run with nothing to search; the run says so. The token picker (#2652) is to
  help.
- The scope is stored with the thread's events, in the user of their start events, beside the email and roles stored
  there already. Whoever may read the thread sees it: its members, anyone with access to the process that made it, and
  sysadmins. Keeping it out of the stored history alone is not possible: a delegated run reads the scope from the start
  event it receives, so the scope is on the wire, and JetStream keeps it there.
- A thread that switches between tokens of different scopes loses the previous answer's sources for one turn. Threads
  stored before this change lose them once, because the carried nodes moved to a new key.
- Only the sources are held back. The conversation of an earlier turn with a wider scope still reaches a narrower turn,
  and its answers may quote knowledge the narrower scope leaves out. A token's thread access is limited by the thread's
  agents, not by its knowledge, so the token can read those answers through the thread API anyway.
- A personal schedule keeps its scope after the token that saved it is revoked or expires. The schedule is its owner's,
  who sees, changes and deletes it on the Schedules page. Saving it with a login lifts the scope, and nothing on the
  page shows that a schedule has one.

### Related Decisions

- `2026_12_14_api_token_scope_as_third_access_ceiling`: the scope and its tier; this ADR replaces its decision to keep
  the scope out of runs.
- `2026_12_14_personal_schedules_run_in_the_owners_name`: personal schedules and the owner rebuilt at each due
  occurrence, onto which this ADR puts the stored scope.
- `2026_09_11_async_user_memory_storage_as_the_only_mode`: the memory writer, which this ADR does not check as a
  delegation.
