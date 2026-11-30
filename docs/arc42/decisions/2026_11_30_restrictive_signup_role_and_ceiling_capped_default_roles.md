# A Restrictive Signup Role, and Default Roles Capped by the Tenant Ceiling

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

- **Least privilege at signup.** A new user starts with chat and nothing else until an admin grants more.
- **No change for existing users.** No stored role and no role assignment is rewritten.
- **A per-deployment choice.** Operators who want the old behaviour keep it by setting one variable.
- **Works on every model roster.** GPU and CPU deployments serve different model names.
- **No role edits when models change.** Adding or renaming a model must not require touching roles in every tenant.

## Decision

### Two new seeded roles

- **`AIHubModelUser`** (the signup default, 14 rules): the service gates chat needs (`openai`, `i18n`, `token`, `file`,
  `myaccount`, `notification`, `suite`, `translation`, `event`, `agent`) and the model capabilities `text-generation`,
  `embedding`, `image-generation` and `reranker`. It holds no agent, knowledge, process, memory or parsing rule.
  `service.agent` is included so that an admin who grants one assistant instance on this role does not also have to add
  the gate. That instance rule alone is enough to chat with an Instructed, Teachable or Document Intelligence assistant;
  `aihub.user.service.thread` is needed only for the Sources, Traces and Memories side panels and for Knowledge
  Extraction or Universal assistants, which ask questions in the chat. For an assistant that uses memory, the admin adds
  `aihub.user.service.usermemory` and `aihub.user.memory.user` so users can see and manage those memories.
- **No memory or parsing rules, on purpose.** Plain model chats never write or read platform memories, so memory pages
  would stay empty, and the organization memory rules would let every new member edit, delete and delete-all the
  tenant's organization memories. OpenWebUI sends uploaded files to the parsing endpoint with the platform's service
  token, so uploads work without `aihub.user.service.parsing`; the rule would only open the direct endpoint.
- **`AIHubTenantUser`** (assigned by admins): the service gates of every tenant-scoped controller except `user`, `role`
  and `access`, the standard blueprints `LLMWrappingAgent`, `FewShotAgent` and `RAGAgent` as `agent.<Class>.>`, and
  `model.>`, `knowledge.>`, `process.>` and the memory rules. Other assistant types stay hidden even where a sysadmin
  added them to the tenant's ceiling.

`AIHubUser` and `AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES` (`AIHubAdmin,AIHubUser`) are unchanged.

### Capabilities and blueprints, never named models or instances

Both roles name model capabilities and blueprint wildcards. The tenant ceiling turns them into concrete models and
instances: a capability the deployment does not serve grants nothing, and on a ceiling as new tenants receive it,
`agent.RAGAgent.>` reaches only the RAG instances the tenant was granted when it created them (wider ceilings: see
Trade-offs).

### The default changes in code and in `.env`

`UserSignupSettings.REGULAR_USER_ROLES`, `.env.dev` and `.env.prod` become `AIHubModelUser`. The compose template passes
both `AIHUB_USER_SIGNUP_*` variables to `sysadmin-api` too: it authenticates through the same `KeycloakAuthHandler` and
creates memberships for users whose first request reaches it, so without them it would hand out the code default
whatever the deployment configured.

### A one-release migration for existing tenants

`NewDefaultRolesMigration` runs on every API start, after the startup tenant is seeded and before the OpenWebUI
provisioning. It creates `AIHubModelUser` and `AIHubTenantUser` in every tenant that lacks them, never edits a stored
role, never touches a user's roles, and is skipped when `CREATE_DEFAULT_ROLES` is off. It is deleted one release after
it ships.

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

## Consequences

### Positive

- New users chat with the tenant's models and see no assistants, knowledge databases or processes (AC 1, 2). The first
  member is still admin (AC 4), `AIHubUser` stays assignable (AC 3), no existing assignment changes (AC 5), and the
  signup role is one variable per deployment (AC 6).
- No role maintenance when models are added, renamed or removed.
- OpenWebUI groups follow automatically: every stored role gets its `aihub:{tenant}:{role}` group with the model and
  assistant rows its rules reach.

### Trade-offs

- k8s and VM deployments set `AIHubUser` explicitly, so they keep it until an operator opts in. The k8s sysadmin-api
  ConfigMap must pass both signup variables before or with the chart's core version bump.
- While the migration exists, a deleted `AIHubModelUser` or `AIHubTenantUser` returns on the next start in every tenant.
- Bot users on the new default reach models but are refused assistants until an admin grants them.
- Exposures reachable through `service.event` that `AIHubUser` already had remain for the new default; the direct
  parsing endpoint is closed to it.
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
- `AIHUB_CREATE_DEFAULT_ROLES=False` together with the new default stops the API at startup, because `AIHubModelUser`
  does not exist in the startup tenant.

### Related Decisions

- `2026_04_14_tenant_scoped_roles`: every role belongs to one tenant, so each tenant needs its own copy of the new
  roles.
- `2026_09_04_model_curation_as_tenant_ceiling_policy`: the ceiling decides which models a capability rule reaches.
- `2026_09_08_standard_blueprints_as_tenant_ceiling`: the ceiling decides which blueprints and instances
  `AIHubTenantUser` reaches.
- `2026_06_16_runtime_derived_access_capability_catalog`: the service gates the roles hold are the ones the catalog
  derives from each controller.
- `2026_11_03_bot_users_identified_only_by_their_channel`: bots check model and agent access per user, so the new
  default limits bot users too.
