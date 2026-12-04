---
title: Default Roles and New-User Role Assignment
description: Which roles every tenant starts with, what each one allows, and how to choose the roles new users receive.
---

# Default Roles and New-User Role Assignment

Every tenant starts with a set of ready-made roles, and every user who joins a tenant is given some of them
automatically. This page lists those roles, explains which ones a new user receives, and shows how to change both.

## Two kinds of roles

Swiss AI Hub has two separate layers of roles. They share the `AIHub` prefix, but they live in different systems and do
different jobs.

| Layer                    | Where it lives                       | Roles                                        | What it decides                                                                |
| ------------------------ | ------------------------------------ | -------------------------------------------- | ------------------------------------------------------------------------------ |
| **Keycloak realm roles** | Keycloak (or your identity provider) | `AIHubAccess`, `AIHubSysAdmin`               | Whether someone may log in at all, and whether they are a system administrator |
| **Application roles**    | Swiss AI Hub, per tenant             | The default roles below, plus any you create | What someone may do inside a tenant                                            |

`AIHubAccess` is the login gate: users without it are refused at login. `AIHubSysAdmin` grants system administration
(tenant lifecycle and infrastructure tools). Both are assigned in Keycloak or through your identity provider's app
roles, never in the Swiss AI Hub admin interface.

Everything else on this page is about **application roles**. Giving someone `AIHubAdmin` makes them an administrator of
one tenant; it does not make them a system administrator, and it does not let them log in without `AIHubAccess`.

## The default application roles

Each role grants one or more access rules in the `aihub.[user|admin].<resource>` grammar described in
[Permissions](../2_permissions/). `>` matches everything below that point.

| Role                  | Access rules                                       | What it allows                                                            |
| --------------------- | -------------------------------------------------- | ------------------------------------------------------------------------- |
| `AIHubUser`           | `aihub.user.>`                                     | Use everything in the tenant: assistants, knowledge, processes, services  |
| `AIHubAdmin`          | `aihub.admin.>`                                    | Administer everything in the tenant: configure, create, and delete        |
| `AIHubAgentUser`      | `aihub.user.agent.>`                               | Use every assistant, and nothing else                                     |
| `AIHubAgentAdmin`     | `aihub.admin.agent.>`                              | Administer every assistant, and nothing else                              |
| `AIHubKnowledgeUser`  | `aihub.user.knowledge.>`                           | Use every knowledge database, and nothing else                            |
| `AIHubKnowledgeAdmin` | `aihub.admin.knowledge`, `aihub.admin.knowledge.>` | Administer every knowledge database and create new ones, and nothing else |
| `AIHubProcessUser`    | `aihub.user.process.>`                             | Use every process, and nothing else                                       |
| `AIHubProcessAdmin`   | `aihub.admin.process`, `aihub.admin.process.>`     | Administer every process and create new ones, and nothing else            |

Two more roles are meant for regular users. `AIHubTenantUser` is what later members of tenants created since this
release receive by default; `AIHubModelUser` is a stricter option for deployments that want new members to only chat
with models.

| Role              | Access rules                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | What it allows                                                                                                                                                                                               |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `AIHubModelUser`  | `aihub.user.service.openai`, `aihub.user.service.i18n`, `aihub.user.service.token`, `aihub.user.service.file`, `aihub.user.service.myaccount`, `aihub.user.service.notification`, `aihub.user.service.suite`, `aihub.user.service.translation`, `aihub.user.service.event`, `aihub.user.service.agent`, `aihub.user.model.text-generation.>`, `aihub.user.model.embedding.>`, `aihub.user.model.image-generation.>`, `aihub.user.model.reranker.>`                                                                                                                                                                                                                                                                                                                                                                                                   | Chat with the models the tenant allows and manage own API tokens. No assistants, knowledge databases, processes or memories.                                                                                 |
| `AIHubTenantUser` | `aihub.user.service.openai`, `aihub.user.service.parsing`, `aihub.user.service.i18n`, `aihub.user.service.token`, `aihub.user.service.file`, `aihub.user.service.knowledge`, `aihub.user.service.myaccount`, `aihub.user.service.notification`, `aihub.user.service.suite`, `aihub.user.service.translation`, `aihub.user.service.event`, `aihub.user.service.agent`, `aihub.user.service.thread`, `aihub.user.service.dataset`, `aihub.user.service.model`, `aihub.user.service.userknowledge`, `aihub.user.service.organizationmemory`, `aihub.user.service.usermemory`, `aihub.user.service.process`, `aihub.user.agent.LLMWrappingAgent.>`, `aihub.user.agent.FewShotAgent.>`, `aihub.user.agent.RAGAgent.>`, `aihub.user.model.>`, `aihub.user.knowledge.>`, `aihub.user.process.>`, `aihub.user.memory.user`, `aihub.user.memory.organization` | Use the tenant's Instructed, Teachable and Document Intelligence assistants, its knowledge databases, processes and every model it allows. Other assistant types stay hidden even where the tenant has them. |

Points that are easy to miss:

- **User and admin access are separate.** `aihub.admin.>` does not include `aihub.user.>`. An administrator who should
  also use the tenant needs both `AIHubAdmin` and `AIHubUser`, which is why the first user receives both by default.
- **`AIHubKnowledgeAdmin` and `AIHubProcessAdmin` need two rules.** `aihub.admin.knowledge.>` covers every existing
  database. Creating a new database is checked against the bare `aihub.admin.knowledge` rule, because a database that
  does not exist yet has no name a rule could match. Processes work the same way with `aihub.admin.process`.
- **The tenant's access ceiling caps every role.** A role never grants more than its tenant allows. In a tenant whose
  ceiling excludes a model or an assistant, `AIHubAdmin` cannot reach it either. See
  [Access Control](../../16_multi_tenancy/4_access_control/).
- **Roles belong to one tenant.** Each tenant has its own copy of these roles. Editing `AIHubUser` in one tenant does
  not change it anywhere else.
- **Service rules are checked first.** Every page and API call first checks a service rule
  (`aihub.user.service.<service>`), then the rule for the resource itself. To give an `AIHubModelUser` holder more, add
  both the resource rule and the service rule it sits behind, or assign `AIHubTenantUser` or `AIHubUser` instead. For
  example, to let model users chat with one assistant, add `aihub.user.agent.<Class>.<assistant id>`. That is enough to
  chat with an Instructed, Teachable or Document Intelligence assistant. Add `aihub.user.service.thread` as well only
  for the Sources, Traces and Memories side panels, or for a Knowledge Extraction or Universal assistant, which ask
  questions in the chat that the user answers. If the assistant uses memory, also add `aihub.user.service.usermemory`
  and `aihub.user.memory.user` so users can see and manage what it remembers.
- **`AIHubModelUser` holds no memory or parsing rules on purpose.** Plain chats with a model never use the platform's
  memories, and the organization memory rules would let every holder edit and delete the whole tenant's organization
  memories. `AIHubTenantUser` does hold them, so every later member of a new tenant can. File uploads in OpenWebUI go
  through the parsing endpoint with the platform's service token, so they work without `aihub.user.service.parsing`.
- **Combining `AIHubModelUser` with a scoped role.** `AIHubModelUser` holds `aihub.user.service.agent`, so adding
  `AIHubAgentUser` shows the assistants. `AIHubKnowledgeUser` and `AIHubProcessUser` on top of `AIHubModelUser` still
  need `aihub.user.service.knowledge` and `aihub.user.service.process`, which neither role holds.
- **The Knowledge Base and AI Assistants apps are for administrators.** The Admin UI offers Knowledge Base only to users
  who hold the knowledge service rule and a knowledge admin rule (`aihub.admin.knowledge` or a rule below it), and AI
  Assistants only to holders of an assistant admin rule. `AIHubUser`, `AIHubTenantUser` and `AIHubKnowledgeUser` use
  knowledge databases in the chat (the `#` picker and the Sources panel) and through assistants, but do not browse them
  in the Admin UI. `AIHubKnowledgeAdmin` holds no service rule, so it opens the app only together with a role such as
  `AIHubTenantUser` or `AIHubUser`.
- **My Account lists services, not the apps the Admin UI offers.** Its list shows, as plain labels, every service the
  user's rules reach. Model users therefore see "AI Assistants", and `AIHubTenantUser` holders also see "Knowledge
  Base", although the Admin UI offers neither app to them.
- **`AIHubTenantUser` reaches only what the tenant's ceiling allows.** Its assistant and knowledge rules are wildcards,
  but a tenant's ceiling normally names only the assistants and knowledge databases the tenant created itself, so that
  is all its holders see. See [Access Control](../../16_multi_tenancy/4_access_control/).
- **Model rules name capabilities, not models.** `AIHubModelUser` and `AIHubTenantUser` grant model capabilities such as
  `text-generation`; the tenant's ceiling decides which models that means. Adding or renaming a model needs no role
  edit.

### When the roles are created

The platform creates the default roles a tenant does not have yet:

- for the startup tenant, every time the API starts, and
- for a tenant a system administrator creates, configures, or provisions.

A role that already exists is **never changed**. Your edits to a default role stay in place across restarts and
upgrades, including rules you removed. For example, you can narrow `AIHubUser` to selected assistants and services
without the platform adding `aihub.user.>` back. When a release changes the rules of a default role, it brings its own
update for existing roles, and its release notes say so.

If you delete a default role in the startup tenant, the next API start creates it again.

Tenants that existed before this release get `AIHubModelUser` and `AIHubTenantUser` only in three cases: the startup
tenant on the next API start, a tenant pushed again through tenant provisioning (`POST /admin/tenants/provision`, which
the LCDM Hub sync uses), or when an admin of the tenant creates them. No other existing tenant is changed.

## What new users receive

A user becomes a member of a tenant the first time they make a request with that tenant in their login token. At that
moment the platform gives them roles:

- The **first member of a tenant** receives the roles in `AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES`.
- A **later member of a tenant created from this release on** receives the roles the tenant stored when it was created:
  by default `AIHubTenantUser`, taken from `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES`. The tenant reads that
  variable only once, when it is created, and only while the platform creates the default roles. On a fresh installation
  this includes the startup tenant.
- A **later member of any older tenant**, or of a tenant that has no configuration yet, receives the roles in
  `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`, by default `AIHubUser`.

"First" is counted per tenant, not per platform: every new tenant has its own first member. On initial setup this is
usually the seeded superuser.

`AIHubTenantUser` lets later members, as far as the tenant's ceiling allows, chat with its models, use its Instructed,
Teachable and Document Intelligence assistants and its processes, and use its knowledge databases in the chat and
through assistants. Other assistant types stay hidden, and the Admin UI offers them neither the Knowledge Base nor the
AI Assistants app. Tenants that exist when you upgrade keep handing out what they handed out before: whatever your
`.env`, Helm values or vault set for `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`.

A tenant counts as created when a system administrator configures or provisions it. A Keycloak tenant group that existed
before the upgrade without being configured therefore counts as new once it is configured. Members who joined it while
it was unconfigured keep the roles they received then.

Roles are given **once**, when the membership is created. Changing these settings later does not change the roles of
existing members. To change an existing member's roles, use
[User Management](../../16_multi_tenancy/3_user_management/).

### Changing which roles new users receive

Set the first two variables in your `.env` file (start from `.env.prod` for production or `.env.dev` for development).
Both take a comma-separated list of role names:

```bash
# Roles assigned to the very first user (typically admin). Comma-separated.
AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES='AIHubAdmin,AIHubUser'
# Roles assigned to regular users when they sign up (comma-separated)
AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubUser'
```

The values shown are the defaults. `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` decides only for tenants that existed before
this release and for tenants without configuration. The roles that tenants created from now on store for their later
members come from a third variable, shown here with its default:

```bash
AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES='AIHubTenantUser'
```

It is not in `.env`, and the Docker Compose template does not pass it. To change it, set it in the `environment:` of
both the `api` and the `sysadmin-api` service in your generated compose file. The Helm chart does not pass it yet. It
affects only tenants created afterwards, and it must name default roles, since a new tenant holds no others; while
`AIHUB_CREATE_DEFAULT_ROLES` is on, the API and sysadmin-api each check their own value and refuse to start otherwise,
with an error that begins `AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES names roles new tenants are not seeded with`.
Leave it empty to have new tenants follow `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` as well.

An upgraded deployment that set its own `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` keeps it for the tenants it already has.
Tenants created after the upgrade give later members `AIHubTenantUser` unless you also set
`AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES`.

To give later members of older tenants the standard role as well:

```bash
AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubTenantUser'
```

To let later members of older tenants only chat with the tenant's models, with no assistants, knowledge databases or
processes, set `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubModelUser'`, and the same role in
`AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` for tenants created from now on.

::: warning
A role you name in `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` must exist in every older tenant. Older tenants do not have
`AIHubTenantUser` or `AIHubModelUser` yet: the startup tenant gets them on the next API start, every other tenant only
when an admin creates them or provisioning pushes the tenant again. Until then, members joining there get no role.
:::

Recreate the `api` and `sysadmin-api` containers afterwards so they read the new values. Both give new members their
roles, depending on which one a user reaches first.

**Every role the startup tenant hands out must exist there.** The API checks this when it starts and refuses to start
otherwise, with an error that begins `Configured signup roles do not exist in the startup tenant`. The check covers
`AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES` and the roles the startup tenant's later members receive: the roles it stored
when it was created, or `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` if it is older than this release. On a startup tenant
that stored its roles, a mistake in `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` is therefore not caught at startup. Other
tenants are **not** checked: a role missing there is silently dropped, so users joining that tenant can end up with no
role at all, and that is never repaired by itself. When you name custom roles, create them in every tenant.

## Turning off the default roles

The setting `AIHUB_CREATE_DEFAULT_ROLES` stops the platform from creating the default roles. It is **not** read from
`.env`: the Docker Compose template sets it to `True` directly on the `api` and `sysadmin-api` services. To turn it off,
set it to `False` on **both** services in your generated compose file. If only one is changed, the startup tenant and
tenants created later are treated differently.

Turning it off does **not** delete roles that already exist. The updates a release brings for existing default roles
still run. New tenants then store no roles of their own; their later members receive
`AIHUB_USER_SIGNUP_REGULAR_USER_ROLES`.

**Do not turn it off on a fresh installation while the signup variables still name the default roles.** No tenant would
have `AIHubUser` or `AIHubAdmin`, so the startup check fails and the API does not start. Instead:

1. Start the platform once with the default roles enabled.
2. Create your own roles in the admin interface.
3. Point `AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES` and `AIHUB_USER_SIGNUP_REGULAR_USER_ROLES` at those roles.
4. Set `AIHUB_CREATE_DEFAULT_ROLES` to `False` on both services and restart.

## Related pages

- [Authentication Setup](../1_authentication_setup/): how users, tenants, and roles are stored
- [Permissions](../2_permissions/): the access-rule grammar
- [User Management](../../16_multi_tenancy/3_user_management/): creating custom roles and changing a member's roles
- [Access Control](../../16_multi_tenancy/4_access_control/): tenant access ceilings
