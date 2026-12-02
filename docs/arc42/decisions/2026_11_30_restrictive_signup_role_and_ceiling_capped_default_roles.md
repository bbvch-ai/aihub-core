# Narrower Signup Roles, and Default Roles Capped by the Tenant Ceiling

## Context

Every member of a tenant except its first receives the roles in `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`, once, when the
membership is created (`KeycloakAuthHandler._resolve_roles_for_new_member`). Until now that was `AIHubUser`
(`aihub.user.>`): every new user could use every assistant, knowledge database and process the tenant's ceiling allows.
Issue #1708 asks for the opposite default:

1. A new user can chat with the models they are allowed to use, but sees no agents or processes.
2. A new user sees no knowledge databases.
3. An admin can still assign the unrestricted role (`AIHubUser`).
4. The first user is still admin.
5. Upgrading does not change the roles of existing users.
6. The signup role can be set per deployment.

Two earlier decisions shape the answer. The tenant ceiling decides which models (ADR
`2026_09_04_model_curation_as_tenant_ceiling_policy`) and which assistant blueprints (ADR
`2026_09_08_standard_blueprints_as_tenant_ceiling`) a tenant reaches, and every role is capped by it. And seeding never
edits a stored role (aihub-core-private#401): a default role is created once per tenant and is then the admins' to
change, so a release cannot reshape it in place without a migration of its own.

Seeding runs only for the startup tenant on each API start and for tenants sysadmin-api creates or provisions. A signup
role that does not exist in a tenant is dropped silently when a member joins (`UserTenantRoleEntity._validate_roles`),
which leaves that member with no role at all, and that is never repaired.

## Decision Drivers

- **Less than everything at signup.** A new user no longer receives `aihub.user.>`, and a deployment can choose a role
  that allows chat and nothing else until an admin grants more.
- **A usable workplace at signup.** A new member can work with the tenant's standard assistants and knowledge without
  waiting for an admin.
- **No change for existing tenants.** A member joining a tenant that exists today receives what they would have received
  before the upgrade, and no stored role or role assignment is rewritten.
- **A per-deployment choice.** `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` keeps existing tenants as they are. Operators who
  want the old behaviour for new tenants too set `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` (`AIHubUser`, or
  empty) by hand-editing their generated compose file; on k8s that is not possible yet.
- **Works on every model roster.** GPU and CPU deployments serve different model names.
- **No role edits when models change.** Adding or renaming a model must not require touching roles in every tenant.

## Decision

### Two new seeded roles

- **`AIHubModelUser`** (the stricter option, 14 rules): the service gates chat needs (`openai`, `i18n`, `token`, `file`,
  `myaccount`, `notification`, `suite`, `translation`, `event`, `agent`) and the model capabilities `text-generation`,
  `embedding`, `image-generation` and `reranker`. It holds no agent, knowledge, process, memory or parsing rule.
  `service.agent` is included so that an admin who grants one assistant instance on this role does not also have to add
  the gate. That instance rule alone is enough to chat with an Instructed, Teachable or Document Intelligence assistant;
  `aihub.user.service.thread` is needed only for the Sources, Traces and Memories side panels and for Knowledge
  Extraction or Universal assistants, which ask questions in the chat. For an assistant that uses memory, the admin adds
  `aihub.user.service.usermemory` and `aihub.user.memory.user` so users can see and manage those memories.
- **No memory or parsing rules, on purpose.** Plain model chats never write or read platform memories, so memory pages
  would stay empty, and the organization memory rules would let every holder edit, delete and delete-all the tenant's
  organization memories. OpenWebUI sends uploaded files to the parsing endpoint with the platform's service token, so
  uploads work without `aihub.user.service.parsing`; the rule would only open the direct endpoint.
- **`AIHubTenantUser`** (what later members of new tenants receive): the service gates of every tenant-scoped controller
  except `user`, `role` and `access`, the standard blueprints `LLMWrappingAgent`, `FewShotAgent` and `RAGAgent` as
  `agent.<Class>.>`, and `model.>`, `knowledge.>`, `process.>` and the memory rules. Other assistant types stay hidden
  even where a sysadmin added them to the tenant's ceiling.

`AIHubUser` and `AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES` (`AIHubAdmin,AIHubUser`) are unchanged.

### Capabilities and blueprints, never named models or instances

Both roles name model capabilities and blueprint wildcards. The tenant ceiling turns them into concrete models and
instances: a capability the deployment does not serve grants nothing, and on a ceiling as new tenants receive it,
`agent.RAGAgent.>` reaches only the RAG instances the tenant was granted when it created them (wider ceilings: see
Trade-offs).

### New tenants give later members `AIHubTenantUser`; existing tenants keep `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`

The team chose the Standard role, `AIHubTenantUser`, for new tenants so that their new members get a usable workplace:
the standard assistants, knowledge databases, processes and models the tenant's ceiling allows. Tenants that exist when
a deployment upgrades keep handing out what they handed out before.

- **Stored on the tenant, once.** `TenantMetadataEntity.later_member_roles` is written only when a tenant is created:
  the startup tenant on first boot, and sysadmin-api's configure and the create branch of provision. Its value comes
  from `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` (`UserSignupSettings.NEW_TENANT_LATER_MEMBER_ROLES`, code
  default `AIHubTenantUser`) through `UserSignupSettings.later_member_roles_for_new_tenant`. No API, DTO or update path
  changes it afterwards; re-provisioning an existing tenant leaves it alone.
- **Absent means "older tenant".** Every tenant created before this release has no such field. The field defaults to
  `None`, not `ListField`'s `[]`, so a save of another field never writes it, and a stored empty list still counts as a
  stored value.
- **Not written while `CREATE_DEFAULT_ROLES` is off.** A new tenant then holds none of the default roles, and storing
  their names would also override custom roles an operator created under the names in `REGULAR_USER_ROLES`. Such tenants
  behave as before.
- **Resolver order.** The first member of a tenant gets `FIRST_ADMIN_USER_ROLES`; a later member gets the tenant's
  stored roles, or `REGULAR_USER_ROLES` when it stored none or has no metadata
  (`UserSignupSettings.later_member_roles_for`, called from `KeycloakAuthHandler._resolve_roles_for_new_member`).
- **`REGULAR_USER_ROLES` stays `AIHubUser`.** `AIHubModelUser` is the stricter option for instances that want chat-only
  signups.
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

Existing tenants get `AIHubModelUser` and `AIHubTenantUser` only where seeding already runs or an admin creates them:
the startup tenant (seeded on every start) and a tenant re-pushed through `POST /admin/tenants/provision`, which
re-seeds.

## Considered Alternatives

### Rejected: named models from the order form

The order template lists models by name. GPU configurations serve other names (`Qwen3-VL-30B-A3B-Instruct-FP8`), so a
GPU tenant would have been left without a chat model. A stored role is also frozen at seeding, so every later model
change would have needed a migration across tenants.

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

- New members of new tenants get the standard assistants, knowledge databases, processes and models the tenant's ceiling
  allows, and no other assistant types. Fresh installations and every new tenant give a usable workplace.
- AC 5 holds for tenants, not only for users: an existing tenant hands out the same role after the upgrade as before.
- Where `AIHubModelUser` is configured, members get what #1708 asked for: chat with the tenant's models and no
  assistants, knowledge databases or processes (AC 1, 2). That is `REGULAR_USER_ROLES` for existing tenants and
  `NEW_TENANT_LATER_MEMBER_ROLES` for new ones. The first member is still admin (AC 4), `AIHubUser` stays assignable (AC
  3), and the signup roles are set per deployment (AC 6).
- No role maintenance when models are added, renamed or removed.
- OpenWebUI groups follow automatically: every stored role gets its `aihub:{tenant}:{role}` group with the model and
  assistant rows its rules reach.

### Trade-offs

- `REGULAR_USER_ROLES` no longer decides the role in tenants created from now on, including the startup tenant of a
  fresh installation. An upgraded deployment that customised it keeps its value for the tenants it already has; new
  tenants give `AIHubTenantUser` unless the new variable is set (compose: by hand on both services; k8s: not
  configurable until the follow-up).
- The stored value is not visible in sysadmin-web and cannot be changed through the API; changing it for one tenant
  takes a database edit.
- A deleted `AIHubTenantUser` in a new tenant other than the startup tenant leaves its later members with no role, as
  any missing signup role does today. The startup tenant gets it back on the next start while `CREATE_DEFAULT_ROLES` is
  on; with it off, the startup check fails and names the stored roles.
- On a startup tenant that stored its roles, a typo in `REGULAR_USER_ROLES` is no longer caught at startup.
- Switching `REGULAR_USER_ROLES` to one of the new roles on an upgraded multi-tenant deployment requires that role in
  every older tenant.
- k8s: the chart passes `REGULAR_USER_ROLES` (`AIHubUser`) and not the new variable, so existing tenants keep
  `AIHubUser` and new tenants get `AIHubTenantUser`. The chart passes the signup variables to the api ConfigMap only, so
  sysadmin-api uses the code defaults, which equal the chart's. An instance that overrides `api.userSignup` gets its
  override only for members whose first request reaches the api; that gap predates this decision.
- Tenants pushed in by the LCDM Hub are new tenants too: their later members get `AIHubTenantUser` instead of
  `AIHubUser`.
- New members of new tenants see knowledge databases and the standard assistants by default; AC 1 and 2 of #1708 need an
  operator to choose `AIHubModelUser`.
- `AIHubTenantUser` holds the organization memory rules, so every later member of a new tenant can edit and delete the
  tenant's organization memories.
- Bot users on `AIHubModelUser` reach models but are refused assistants until an admin grants them.
- Exposures reachable through `service.event` that `AIHubUser` already had remain for both new roles; the direct parsing
  endpoint is closed to `AIHubModelUser` only.
- The Admin UI offers Knowledge Base only to knowledge admins, as it has offered AI Assistants only to assistant admins
  since #1873. `AIHubTenantUser`, `AIHubKnowledgeUser` and `AIHubUser` use knowledge in the chat and through assistants
  and no longer browse it in the Admin UI.
- The explicit service lists do not follow controllers added later, which `AIHubUser` (`aihub.user.>`) reaches at once;
  a future release that needs them must bring its own migration. On tenants with only the standard blueprints,
  `AIHubTenantUser` and `AIHubUser` behave almost the same; the difference shows where a sysadmin granted more.
- Tenants whose ceiling is `aihub.admin.>` (allowed through `AIHUB_STARTUP_TENANT_ACCESS_RULES`, and found on older
  tenants) let `AIHubTenantUser` reach every instance of the standard assistant types and every knowledge database in
  the deployment, as `AIHubUser` already does today. Only a ceiling that names the tenant's own resources confines the
  role.
- A tenant that already holds a custom role under one of the new names keeps it, and new members receive that role.
- `AIHUB_CREATE_DEFAULT_ROLES=False` on a fresh installation stops the API at startup while the signup variables name
  default roles, because `AIHubUser` and `AIHubAdmin` do not exist in the startup tenant, as before.

### Related Decisions

- `2026_04_14_tenant_scoped_roles`: every role belongs to one tenant, so each tenant needs its own copy of the new
  roles.
- `2026_09_04_model_curation_as_tenant_ceiling_policy`: the ceiling decides which models a capability rule reaches.
- `2026_09_08_standard_blueprints_as_tenant_ceiling`: the ceiling decides which blueprints and instances
  `AIHubTenantUser` reaches.
- `2026_06_16_runtime_derived_access_capability_catalog`: the service gates the roles hold are the ones the catalog
  derives from each controller.
- `2026_11_03_bot_users_identified_only_by_their_channel`: bots check model and agent access per user, so the signup
  role limits bot users too.
