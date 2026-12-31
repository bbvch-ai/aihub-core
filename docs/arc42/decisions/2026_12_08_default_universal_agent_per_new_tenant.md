# A Default Universal Agent for Each New Tenant

## Context

`AIHubTenantUser`, the role later members of new tenants receive, grants no assistant by blueprint (ADR
`2026_11_30_restrictive_signup_role_and_ceiling_capped_default_roles`). A new member should still be able to try an
assistant at once, so every new tenant gets one ready-made assistant, a Universal Agent profile named "General
Assistant", which its `AIHubTenantUser` role may use.

Several facts constrain where and how it is made:

- **Tenants are created in two services.** sysadmin-api configures a tenant from sysadmin-web
  (`TenantAdminService.create_tenant_metadata`) and creates or updates one for the LCDM Hub (`provision_tenant`). The
  main API creates the startup tenant at its first boot (`initialize_startup_tenant`).
- **Profiles are created in the main API,** against the blueprint's announced schema and form, which exist only once the
  Universal Agent has answered a discovery round. The Universal Agent lives in `ee`, which no open package may import,
  and it may not run at all.
- **The tenant and role editors save the whole rule list they loaded.** A rule added after an editor opened is lost when
  it saves.
- **The bare class root does not reach an instance.** `aihub.admin.agent.UniversalAgent` is four tokens, an instance's
  permission five, so a ceiling granting the blueprint lets a tenant create Universal assistants but not use one it did
  not create. Chat and the OpenWebUI grants check the instance.
- **Profiles are stored deployment-wide,** in one collection, and saving one, a role or a tenant fires hooks that
  schedule OpenWebUI syncs on the event loop.

## Decision Drivers

- **Creating a tenant never waits on the Universal Agent,** and never fails because of it.
- **An admin's edit or deletion of the assistant is final.** The platform does not recreate or reset it.
- **No backfill.** Existing tenants get none.
- **The `ee` boundary holds.** The profile comes from the Universal Agent itself, not from open code.
- **Grants survive stale forms.** An editor opened before the assistant exists must not drop its rules.
- **The ceiling stays as the sysadmin set it.** An empty ceiling, or one without the Universal Agent, gets no assistant
  and no rule.
- **No assistant that cannot work.** A profile naming a model the deployment does not have is worse than none.
- **No new setting.**

## Decision

### The ceiling decides, through `AccessChecker`

`DefaultTenantAgentGrant.ceiling_level` asks `AccessChecker` what a tenant's final ceiling grants the blueprint
`aihub.user.agent.UniversalAgent`, for a subject holding every rule. ADMIN or USER means the tenant gets a default
assistant; DENIED means none, and nothing is stored or granted. An instance rule alone does not count.

`UniversalAgent` joins the default `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES` (code, `.env.dev`, `.env.prod`), so a
tenant created with the default ceiling gets one. This supersedes ADR `2026_09_08_standard_blueprints_as_tenant_ceiling`
for new tenants: the Universal Agent is now a standard blueprint.

### Two entry points: sysadmin-web's configure and the first boot

- **sysadmin-api `create_tenant_metadata`:** validation, default roles, the superuser, the role rule, then the metadata
  write last.
- **The startup tenant's first boot:** the metadata, Keycloak, the default roles, then the role rule from the stored id.
- **Not `provision_tenant`.** The LCDM Hub pushes tenants with its own rules and re-pushes them; its tenants get the
  Universal Agent root in their ceiling by default but no assistant.

### The id and grants are written when the tenant is created

The id is `general-assistant-<12 hex digits>` (`DefaultTenantAgentGrant.new_agent_id`), random so that a tenant deleted
and created again under the same id never inherits rules naming the old tenant's assistant. It is stored as
`TenantMetadataEntity.default_agent_id`, and two rules are written before the profile exists:

- **in the ceiling,** the instance rule at the level the ceiling grants the blueprint
  (`aihub.admin.agent.UniversalAgent.<id>` or the user rule), unless the ceiling already reaches the instance at that
  level (`aihub.admin.>` does);
- **in `AIHubTenantUser`,** `aihub.user.agent.UniversalAgent.<id>`.

No `<Id>Admin` role is created: the tenant's admins reach the assistant through their wider rules. When a default agent
id is stored, the metadata is inserted, never upserted (`save(force_insert=True)`), so two concurrent configures of one
tenant cannot both write: the loser's `NotUniqueError` becomes a 409 "already configured". The LCDM path and a configure
without the Universal Agent keep the upsert.

### A reconciler in the main API creates the profile

`DefaultTenantAgentService.reconcile` runs after every agent discovery round
(`AgentEndpointsDiscoveryService._after_round`, every 60 s), on the holder of the discovery recorder lease only, and
only once the lifespan has connected the access and agent-config hooks. Each round:

1. **Pending tenants first:** those with a `default_agent_id` and no `default_agent_created_at`. With none, nothing else
   is read.
2. **Resolve the profile, only while a tenant is pending:** the Universal Agent class present and online, its
   `general-assistant` template present, the template passing the class's own create validation
   (`AgentService.validated_instance_config`), and LiteLLM's model list read with the master key
   (`ModelService.get_catalog`). Every model picker of the template must be listed
   (`ModelLimitValidator.served_violations`) and every model-bound value within its model's limits
   (`violations_against`). Any failure ends this part of the round; the tenants stay pending.
3. **Per pending tenant,** each failing on its own:
   - **Ceiling:** the instance rule is re-added once if an admin removed it while the blueprint is still granted. A
     ceiling that no longer grants the blueprint finishes the tenant without an assistant.
   - **Profile:** created from the template under the tenant's id with `AgentService.insert_instance`, the storing half
     of the create endpoint, marked `default_for_tenant_id`. A profile already there that carries the marker is kept;
     one without it is someone else's, logged once as an error, and the tenant waits.
   - **Role:** the role rule is ensured. A deleted `AIHubTenantUser` is not recreated; the tenant finishes without it.
   - **Done:** `default_agent_created_at` is stamped with an atomic update that fires no hook. The tenant is never
     looked at again, which is what makes an admin's edit or deletion final.
4. **The sweep** (below) runs every round, independent of steps 2 and 3.

The profile, ceiling and role saves run on the event loop, because the hooks they fire schedule OpenWebUI syncs there;
only side-effect-free reads and the stamp go to a thread. Every failure cause warns once per process, keyed by the cause
and never by the message (the class offline, the template missing or rejected, the model list unreachable by status or
exception type, the missing models, the fields beyond their models' limits). A class never discovered, as on a
deployment without `ee`, is logged at info. A successful resolve clears the keys, so a cause that comes back warns
again.

### The profile is the `general-assistant` template of the Universal Agent

`ee/app/universal_agent/templates/general_assistant.py`, published with the class's other templates on discovery and
listed in every tenant's Admin UI as well. It answers with `text-generation/Kimi-K2.6`, uses
`text-generation/gemma-4-31B-it` as task model, `embedding/bge-m3` and `reranker/bge` for attached files and knowledge,
searches every collection the user may read, and keeps memories, the document and table tools and the agent tools off.

### Every model must be listed, or the tenant waits

There is no model setting and no fallback template. A deployment that does not list every model the template names (GPU
rosters, Kubernetes without Infomaniak) gets no default assistant, and a tenant created there gets one as soon as the
models are listed. Listed means LiteLLM knows the model, not that its provider answers: a listed but broken upstream
still gives an assistant that fails at chat time.

### Web search and web fetch are on for the default assistant

The template sets `WebSearchConfig()` and `WebFetchConfig()` at their defaults. This deviates from ADR
`2026_11_25_agents_search_the_web_through_searxng` ("off unless an admin turns it on") for this one profile: a demo
assistant that cannot look anything up is not much of a demo. Web Search still runs only when the user switches its chat
toggle on, off by default; web fetch runs when a message links pages. Code Interpreter is a per-chat toggle with no
profile field, so it stays off by default too.

### Tenant deletion: a guarded sweep

Each round reads the profiles marked `default_for_tenant_id`; with none, it stops. It also stops while no tenant is
stored at all, so a read that only looks empty deletes nothing. A profile whose `(tenant, id)` pair no tenant stores any
more is an orphan, and it is deleted through `AgentService.delete_agent_instance` (a 404 is ignored) only after two
consecutive sweeps of the same process saw it. The sightings are cleared whenever the lease is not held, provisioning is
not enabled yet, or a sweep fails, so a lease handed over never deletes on a single sighting.

## Considered Alternatives

### Rejected: a main-API endpoint sysadmin-api calls at creation (A)

Creating a tenant would wait on, and fail with, the main API and the Universal Agent.

### Rejected: inferring "done" from the profile's absence (B)

An admin's deletion would then be undone on the next round.

### Rejected: a NATS or Redis nudge from sysadmin-api (C)

A lost message leaves a tenant without its assistant, so a periodic pass is needed anyway, and the nudge only saves one
round.

### Rejected: writing the grants from the reconciler only (D)

A tenant or role editor opened before the round would drop them on save.

### Rejected: appending the instance rule to every ceiling

It would widen ceilings a sysadmin emptied or left without the Universal Agent.

### Rejected: an id derived from the tenant

A tenant deleted and created again under the same id would inherit the old tenant's rules for its assistant.

### Rejected: `aihub.user.agent.UniversalAgent.>` in the role

Profiles are stored deployment-wide, so a wide ceiling would hand every holder every tenant's Universal assistants.

### Rejected: always writing the admin instance rule

A ceiling that grants the blueprint only at user level would gain admin rights over the assistant.

### Rejected: a profile written in open code

It would name `ee`'s fields in packages that must not know them, and drift from the blueprint's own form.

### Rejected: deleting the assistant from sysadmin-api when a tenant is deleted

sysadmin-api does not own profiles; deleting one involves the main API's access and OpenWebUI hooks.

### Rejected: keeping a tenant pending while its `AIHubTenantUser` is missing

An admin who deleted the role on purpose would leave the tenant pending forever.

### Rejected: a model setting, or a GPU template

The user declined a new setting. A second template per roster would have to follow every roster change.

### Rejected: including LCDM-provisioned tenants

The LCDM Hub owns those tenants' rules and re-pushes them; an instance rule added here would be dropped on the next
push.

### Rejected: Code Interpreter on by default

No mechanism exists to switch a chat toggle on per profile, and the user chose not to add one.

## Consequences

### Positive

- A member of a new tenant can chat with an assistant immediately, with nothing for an admin to set up.
- Tenant creation is unaffected by the Universal Agent being down, missing or lacking models.
- Admins own the assistant once it exists; nothing reconciles their changes away.

### Trade-offs

- **No default assistant on rosters without the models:** GPU compose rosters and Kubernetes without Infomaniak. Those
  tenants stay pending and get one if the models are added later.
- **Wide ceilings see every default assistant.** A tenant whose ceiling holds `aihub.admin.>`, `aihub.admin.agent.>`,
  `aihub.user.>` or `aihub.user.agent.>` reaches every tenant's default assistant, and loses one when its tenant is
  swept.
- **Dangling rules.** Rules naming an id whose profile never comes (no `ee`, the Universal Agent offline, models not
  listed, a failed or losing configure) stay in the ceiling and the role. They grant nothing.
- **One round of delay** at least: the assistant appears about a minute or two after the Universal Agent runs, longer
  while discovery rounds are delayed.
- **Pending without `ee`.** Such tenants wait forever, logged once at info.
- **A removed instance rule is added back once,** if an admin removes it before the profile exists.
- **LCDM re-pushes with explicit rules** drop any instance rules a ceiling holds; this predates the default assistant.
- **Queries leave the platform** when a user switches Web Search on, and linked pages are fetched. Without SearXNG,
  Playwright or the browser proxy, such a turn fails; their presence on Kubernetes is not verified.
- **Spreadsheets go to code** when a user switches Code Interpreter on, and every command asks for approval.
- **A vault pinning `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES`** without `UniversalAgent` gives new tenants no
  assistant.

### Related Decisions

- `2026_11_30_restrictive_signup_role_and_ceiling_capped_default_roles`: the role that grants the assistant.
- `2026_09_08_standard_blueprints_as_tenant_ceiling`: superseded for new tenants by `UniversalAgent` in the default
  blueprints.
- `2026_11_25_agents_search_the_web_through_searxng`: web search on for this one profile.
- `2026_04_15_superuser_added_to_every_new_tenant`: the configure order the role rule joins.
