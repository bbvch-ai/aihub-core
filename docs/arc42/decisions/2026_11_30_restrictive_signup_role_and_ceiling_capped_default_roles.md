# A Demo Signup Role and Default Roles Capped by the Tenant Ceiling

## Context

Every member of a tenant except its first receives roles once, when the membership is created
(`KeycloakAuthHandler._resolve_roles_for_new_member`). Until #1708 that was `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`,
`AIHubUser` (`aihub.user.>`): every new user could use every assistant, knowledge database and process the tenant's
ceiling allows. Issue #1708 asks for the opposite default:

1. A new user can chat with the models they are allowed to use, but sees no agents or processes.
2. A new user sees no knowledge databases.
3. An admin can still assign the unrestricted role (`AIHubUser`).
4. The first user is still admin.
5. Upgrading does not change the roles of existing users.
6. The signup role can be set per deployment.

The first version of this decision (#2647) seeded two roles: `AIHubModelUser`, chat with the model capabilities and
nothing else, and `AIHubTenantUser`, the standard blueprints, all knowledge, processes and models. Reviewing it, the
team asked for one role instead, a demo workplace: chat with the standard models and a ready-made assistant, every icon
under an assistant's reply in OpenWebUI working, and nothing else until an admin grants it.

Two earlier decisions shape the answer. The tenant ceiling decides which models (ADR
`2026_09_04_model_curation_as_tenant_ceiling_policy`) and which assistant blueprints (ADR
`2026_09_08_standard_blueprints_as_tenant_ceiling`) a tenant reaches, and every role is capped by it. And seeding never
edits a stored role (aihub-core-private#401): a default role is created once per tenant and is then the admins' to
change, so a release cannot reshape it in place without a migration of its own.

Seeding runs only for the startup tenant on each API start and for tenants sysadmin-api creates or provisions. A signup
role that does not exist in a tenant is dropped silently when a member joins (`UserTenantRoleEntity._validate_roles`),
which leaves that member with no role at all, and that is never repaired.

## Decision Drivers

- **A demo workplace at signup.** A new member can chat with the standard models and a ready-made assistant at once, and
  sees no knowledge databases, processes or other assistants until an admin grants them.
- **Every chat reply panel works.** The icons OpenWebUI shows under an assistant's reply (Traces, Sources, My Files,
  Memories) open for a new member instead of failing.
- **An explicit, reviewable model list.** What a new member may chat with is written in the role, not derived from
  whatever a capability holds on a given deployment.
- **No change for existing tenants.** A member joining a tenant that exists today receives what they would have received
  before the upgrade, and no stored role or role assignment is rewritten.
- **A per-deployment choice.** `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` keeps existing tenants as they are. Operators who
  want the old behaviour for new tenants too set `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` (`AIHubUser`, or
  empty) by hand-editing their generated compose file; on k8s that is not possible yet.

## Decision

### One seeded signup role, `AIHubTenantUser`, with 20 rules

- **11 service gates:** `openai`, `file`, `myaccount`, `notification`, `suite`, `event` and `agent` for chatting at all,
  plus four for the reply panels:
  - `thread` opens the Traces and Sources panels and the questions a Universal assistant asks in later turns;
  - `knowledge` lets the Sources panel show knowledge sources. It opens no database by itself: reads still need a
    knowledge rule, and the Admin UI still offers Knowledge Base only to knowledge admins;
  - `userknowledge` opens My Files, the user's own sandbox home;
  - `usermemory` opens the Memories panel.
- **1 memory rule:** `aihub.user.memory.user`, the user's own memories. The organization memory rules stay out: they
  would let every holder edit and delete the whole tenant's organization memories.
- **8 named model rules,** written literally as their access-rule tokens: `embedding.bge-m3`, `image-generation.flux`,
  `reranker.bge`, `text-generation.Kimi-K2_6`, `text-generation.Ministral-3-14B-Instruct-2512`,
  `text-generation.Qwen3_5-122B-A10B-FP8`, `text-generation.gemma-4-31B-it` and `transcription.whisper-large-v3`. They
  match the LiteLLM names through `AccessChecker.model_user_rule`; a model a deployment does not serve under that name
  matches nothing.
- **No agent, knowledge, process, parsing, token or translation rule.** OpenWebUI uploads go through the parsing
  endpoint with the platform's service token, so they work without `service.parsing`.
- **A 21st rule per tenant:** `aihub.user.agent.UniversalAgent.<id>` for the tenant's default assistant, added when the
  tenant is created. See ADR `2026_12_08_default_universal_agent_per_new_tenant`.

`AIHubUser` and `AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES` (`AIHubAdmin,AIHubUser`) are unchanged.

### `AIHubModelUser` is no longer seeded

Two signup roles that differ only by a default assistant and a few panels would make every operator choose between
near-identical options, and the demo role already is the strict one: it grants no assistant but the tenant's own. Stored
copies are left alone, since seeding never edits or deletes a role. `NEW_TENANT_LATER_MEMBER_ROLES` must name seeded
roles, so a deployment still naming `AIHubModelUser` there does not start while `AIHUB_CREATE_DEFAULT_ROLES` is on.

### New tenants give later members `AIHubTenantUser`; existing tenants keep `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`

Tenants that exist when a deployment upgrades keep handing out what they handed out before.

- **Stored on the tenant, once.** `TenantMetadataEntity.later_member_roles` is written only when a tenant is created:
  the startup tenant on first boot, and sysadmin-api's configure and the create branch of provision. Its value comes
  from `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` (`UserSignupSettings.NEW_TENANT_LATER_MEMBER_ROLES`, code
  default `AIHubTenantUser`) through `UserSignupSettings.later_member_roles_for_new_tenant`. No API, DTO or update path
  changes it afterwards; re-provisioning an existing tenant leaves it alone.
- **Absent means "older tenant".** Every tenant created before #1708 has no such field. The field defaults to `None`,
  not `ListField`'s `[]`, so a save of another field never writes it, and a stored empty list still counts as a stored
  value.
- **Not written while `CREATE_DEFAULT_ROLES` is off.** A new tenant then holds none of the default roles, and storing
  their names would also override custom roles an operator created under the names in `REGULAR_USER_ROLES`. Such tenants
  behave as before.
- **Resolver order.** The first member of a tenant gets `FIRST_ADMIN_USER_ROLES`; a later member gets the tenant's
  stored roles, or `REGULAR_USER_ROLES` when it stored none or has no metadata
  (`UserSignupSettings.later_member_roles_for`, called from `KeycloakAuthHandler._resolve_roles_for_new_member`).
- **`REGULAR_USER_ROLES` stays `AIHubUser`.**
- **Startup validation of both.** The API checks that the first-admin roles and the roles the startup tenant's later
  members receive (stored, or `REGULAR_USER_ROLES`) exist in the startup tenant, and that
  `NEW_TENANT_LATER_MEMBER_ROLES` names only seeded default roles, since a new tenant holds no others.

A Keycloak tenant group that existed before the upgrade without tenant metadata counts as new when a system
administrator configures it or the LCDM Hub provisions it afterwards. Members who joined it while it was unconfigured
keep the roles they received then.

### `REGULAR_USER_ROLES` unchanged; the new setting in code only

`UserSignupSettings.REGULAR_USER_ROLES`, `.env.dev` and `.env.prod` stay `AIHubUser`. `NEW_TENANT_LATER_MEMBER_ROLES`
has its default in code only. A new key in `.env.prod` fails VM deploys (`validate_env`) until every vault has it, and a
`${VAR}` in the compose template makes `.env.prod` require it (`make check-env`). Operators override it in the
`environment:` of both `api` and `sysadmin-api` in their generated compose file.

The compose template passes both `AIHUB_USER_SIGNUP_*` variables to `sysadmin-api` too: it authenticates through the
same `KeycloakAuthHandler` and creates memberships for users whose first request reaches it, so without them it would
hand out the code default whatever the deployment configured.

### No data migration

The rules of a stored `AIHubTenantUser` are not rewritten, and stored `AIHubModelUser` copies are not deleted. A
deployment that seeded the first version cleans up by hand: list the `AIHubModelUser` holders, give them
`AIHubTenantUser` or `AIHubUser`, delete the role, and set `AIHubTenantUser` to the 20 rules.

## Considered Alternatives

### Rejected: capability wildcards (`aihub.user.model.text-generation.>`)

The first version's choice. It hands a new member every model a capability holds on that deployment, including large or
costly ones added later, which a demo role should not reach unreviewed. The named list is explicit and reviewable, at
the cost of the gaps listed under Consequences.

### Rejected: keeping `AIHubModelUser`

See above: a second signup option nearly identical to the first, and one whose holders could not use the reply panels.

### Rejected: returning early on sign-in when a tenant has metadata

A sign-in to an unconfigured tenant leaves an empty membership row, and the first member of a tenant configured later is
then not made its admin. Skipping the membership sync once metadata exists would fix that path, but it also re-grants
rows an admin emptied on purpose in configured tenants while the user belongs to an unconfigured one. The bug predates
#1708 and is left as it is.

### Rejected: repairing empty membership rows in configured tenants

An empty row is indistinguishable from one an admin emptied on purpose.

### Rejected: filling in the memberships of early members when a tenant is configured

The issue does not ask for it, and the bug it would fix predates #1708; the team chose to leave it as it is.

### Rejected: narrowing `AIHubUser` in place

It would narrow every existing user, which AC 5 forbids, and the stored copies in existing tenants would not change
anyway, because seeding never edits a role.

### Rejected: seeding every tenant on every start

It would bring back every default role an admin deleted, in every tenant, on every start.

### Rejected: a fallback in the auth handler

Falling back to another role when the configured one is missing in a tenant would be a hidden rule that operators could
not see or configure.

### Rejected: validating the signup roles in every tenant at startup

Every multi-tenant deployment would fail to start on upgrade until each tenant held the new role.

### Rejected: changing the deployment-wide default with a migration that creates the roles in every tenant

What every existing tenant hands out would change on upgrade, and while the migration existed, roles an admin deleted
would come back on every start.

### Rejected: deciding by `created_at`

A hidden cutoff in code, not adjustable per tenant, and wrong for restored or re-pushed tenants.

### Rejected: exposing the new setting in `.env.prod` and compose now

Every VM's `validate_env` would fail until all vaults carry the key. Making it configurable through `.env.prod`, the
vaults, the compose template and the Helm chart is a follow-up that needs one coordinated release.

## Consequences

### Positive

- New members of new tenants chat with the standard models and the tenant's default assistant, and every panel under an
  assistant's reply works. They see no knowledge databases, processes or other assistants (AC 1, 2). The first member is
  still admin (AC 4), `AIHubUser` stays assignable (AC 3), and the signup roles are set per deployment (AC 6).
- AC 5 holds for tenants, not only for users: an existing tenant hands out the same role after the upgrade as before.
- OpenWebUI groups follow automatically: every stored role gets its `aihub:{tenant}:{role}` group with the model and
  assistant rows its rules reach.

### Trade-offs

- **Models by name have gaps.** GPU compose rosters serve only `embedding/bge-m3` and `reranker/bge` of the eight.
  Kubernetes deployments serve Kimi, Ministral and Qwen only with Infomaniak, flux only with an Infomaniak image
  endpoint, and have no `whisper-large-v3`. Holders see fewer models there, and an admin adds rules for the models
  served. Renaming a model in LiteLLM silently drops it from the role.
- **New menu entries.** Holders see Conversations, My Files and User Memories in the Admin UI. Through the thread API a
  member can add another member to their own thread, as `AIHubUser` holders already can. My Files accepts uploads of up
  to 100 MB with no quota.
- **Lost against the first version:** processes, the standard assistant types, knowledge until granted, API tokens and
  the translate button.
- **Not governed by the role.** OpenWebUI transcribes voice input with the platform's own account, so the transcription
  rule does not switch it. Read aloud and the thumbs up/down rating are OpenWebUI deployment settings
  (`USER_PERMISSIONS_CHAT_TTS`, `ENABLE_MESSAGE_RATING`), off by default.
- **The early sign-in bug remains.** A member who signs in to a tenant before it is configured keeps an empty membership
  row, and the tenant may be left without an `AIHubAdmin` until a sysadmin assigns one.
- `REGULAR_USER_ROLES` no longer decides the role in tenants created from now on, including the startup tenant of a
  fresh installation. An upgraded deployment that customised it keeps its value for the tenants it already has; new
  tenants give `AIHubTenantUser` unless the new variable is set (compose: by hand on both services; k8s: not
  configurable until the follow-up).
- The stored value is not visible in sysadmin-web and cannot be changed through the API; changing it for one tenant
  takes a database edit.
- A deleted `AIHubTenantUser` in a new tenant other than the startup tenant leaves its later members with no role, as
  any missing signup role does. The startup tenant gets it back on the next start while `CREATE_DEFAULT_ROLES` is on;
  with it off, the startup check fails and names the stored roles.
- On a startup tenant that stored its roles, a typo in `REGULAR_USER_ROLES` is no longer caught at startup.
- k8s: the chart passes `REGULAR_USER_ROLES` (`AIHubUser`) and not the new variable, so existing tenants keep
  `AIHubUser` and new tenants get `AIHubTenantUser`. The chart passes the signup variables to the api ConfigMap only, so
  sysadmin-api uses the code defaults, which equal the chart's.
- Tenants pushed in by the LCDM Hub are new tenants too: their later members get `AIHubTenantUser` instead of
  `AIHubUser`, but no default assistant.
- The explicit service list does not follow controllers added later, which `AIHubUser` (`aihub.user.>`) reaches at once;
  a future release that needs them must bring its own migration.
- A tenant that already holds a custom role under the name `AIHubTenantUser` keeps it, and new members receive that
  role.
- `AIHUB_CREATE_DEFAULT_ROLES=False` on a fresh installation stops the API at startup while the signup variables name
  default roles, because `AIHubUser` and `AIHubAdmin` do not exist in the startup tenant, as before.

### Related Decisions

- `2026_12_08_default_universal_agent_per_new_tenant`: the default assistant the role's per-tenant rule grants.
- `2026_04_14_tenant_scoped_roles`: every role belongs to one tenant, so each tenant needs its own copy of the role.
- `2026_09_04_model_curation_as_tenant_ceiling_policy`: the ceiling decides which models a tenant reaches; the role's
  named models are capped by it.
- `2026_09_08_standard_blueprints_as_tenant_ceiling`: the ceiling decides which blueprints and instances a tenant
  reaches.
- `2026_06_16_runtime_derived_access_capability_catalog`: the service gates the role holds are the ones the catalog
  derives from each controller.
- `2026_11_03_bot_users_identified_only_by_their_channel`: bots check model and agent access per user, so the signup
  role limits bot users too.
