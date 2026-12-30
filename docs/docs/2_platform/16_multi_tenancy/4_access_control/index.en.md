---
title: Technical reference - Access control
---

# Technical reference: Access control

This chapter documents the technical details of how the platform enforces access control. This information is useful for
system administrators configuring tenants and roles, and for developers extending the platform.

## Access rule format

Access rules use a hierarchical pattern: `aihub.[user|admin].<service>.<resource>.<identifier>`

Examples:

```
aihub.user.agent.>                      # All agents (user access)
aihub.admin.agent.research.*            # All research agents (admin access)
aihub.user.knowledge.hr-docs.policies   # Specific knowledge namespace
aihub.admin.service.tenant              # Tenant management service
```

### Wildcards

**Single-level** (`*`) matches exactly one segment:

- `agent.research.*` matches `agent.research.instance-1` but not `agent.research.team.instance-1`

**Multi-level** (`>`) matches one or more segments at the end:

- `agent.>` matches `agent.research.instance-1`, `agent.analysis.team.special`, and any other agent path
- Must be the last token in the rule

### Admin vs user rules

Rules starting with `aihub.admin.*` grant administrative access. Users with admin access automatically have equivalent
user access.

A user with `aihub.admin.agent.>` can access resources requiring either `aihub.admin.agent.*` or `aihub.user.agent.*`.

### The chat interface is a separate axis

The rules above govern the platform API. The chat interface has its own administrator role, granted by the
`AIHubSysAdmin` Keycloak realm role rather than by any tenant role or access rule. Holding `aihub.admin.*` in a tenant
does not make you a chat administrator, and being a chat administrator does not grant visibility into other users'
uploads or conversations - those are scoped to their owner by default. See
[ADR: Scope OpenWebUI Admins to Their Own Files and Chats](/arc42/decisions/2026_09_07_openwebui_admin_scoped_to_own_data.md).

## Permission resolution

When a request arrives, the platform:

1. Extracts the user's identity from the authentication token
2. Reads the `X-Tenant-Id` header to determine the tenant context
3. Queries the user's roles within that specific tenant
4. Collects all access rules from those roles
5. Retrieves the tenant's access rules
6. Checks that the tenant, the user and, for an API token, the token's scope all permit the requested action

```mermaid
sequenceDiagram
    participant User
    participant API
    participant Database

    User->>API: Request with X-Tenant-Id
    API->>Database: Get user roles in tenant
    Database-->>API: Role IDs
    API->>Database: Get access rules for roles
    Database-->>API: User access rules
    API->>Database: Get tenant access rules
    Database-->>API: Tenant access rules
    API->>API: Check both rule sets
    API-->>User: Success or 403 Forbidden
```

### Three-layer checking

Access requires passing every layer that applies:

**Layer 1: Tenant boundary** - Does the tenant allow this resource at all?

If the tenant's access rules don't include the requested resource, access is denied immediately without checking user
roles.

**Layer 2: User permissions** - Does the user's role permit this action?

After confirming the tenant allows the resource, the system checks if the user's roles grant the required permission.

**Layer 3: Token scope** - Does the API token used for the request allow this resource?

A request made with a user-issued API token is also checked against the token's scope, a list of access rules in the
same format. The scope also limits [service-level permissions](#service-level-permissions), so it must name the services
the token calls. It can only narrow access, never widen it. The default scope, `aihub.admin.>`, lets everything through.
Logins and the platform's static superuser token have no scope, so this layer does not apply to them. See
[API tokens](../../18_api/5_api_tokens/#limit-what-a-token-reaches).

Every layer that applies must pass for access to be granted.

### Example

Tenant has: `aihub.user.agent.research.*`

User has: `aihub.user.agent.>` (from their role)

User requests: `aihub.user.agent.research.instance-1`

- Tenant check: ✓ (tenant allows research agents)
- User check: ✓ (user role allows all agents)
- Result: Access granted

User requests: `aihub.user.agent.finance.instance-1`

- Tenant check: ✗ (tenant only allows research agents)
- Result: Access denied (user check not evaluated)

The same user, calling with an API token scoped to `aihub.user.service.agent` and
`aihub.user.agent.research.instance-1`, requests: `aihub.user.agent.research.instance-2`

- Tenant check: ✓ (tenant allows research agents)
- User check: ✓ (user role allows all agents)
- Scope check: ✗ (the token is limited to `instance-1`)
- Result: Access denied

## Service-level permissions

Each service requires a base permission: `aihub.user.service.<service-name>`

Before checking resource-specific permissions, the system verifies the user has access to the service itself.

To access an agent, you need:

- Service access: `aihub.user.service.agent`
- Resource access: `aihub.user.agent.<agent-class>.<agent-id>`

If the tenant doesn't grant service access, no resources in that service are accessible regardless of other rules.

## Path parameter substitution

Permission templates use placeholders that resolve from the request:

Template: `aihub.user.agent.{agent_class}.{agent_id}`

Request: `GET /api/v1/agents/research/instance-alpha`

Resolved permission: `aihub.user.agent.research.instance-alpha`

The system checks this concrete permission against the user and tenant access rules.

## Access levels

The system returns three levels:

**ACCESS_DENIED**: No permission. Returns HTTP 403.

**ACCESS_USER**: User-level access to view and interact with the resource.

**ACCESS_ADMIN**: Admin-level access to modify, configure, or delete the resource.

Controllers can differentiate between user and admin access for audit purposes, though many operations only check
whether access is granted (not denied).

## Configuration through environment

Configure default behavior through environment variables:

```bash
# Startup tenant (seeded on first boot; an ordinary tenant thereafter).
# Leave ACCESS_RULES empty to derive the ceiling from the models this instance serves,
# minus AIHUB_TENANT_DEFAULT_ACCESS_EXCLUDED_MODELS. Set "aihub.admin.>" for unrestricted
# access, which also skips the model-gateway lookup at first boot.
AIHUB_STARTUP_TENANT_NAME="Swiss AI Hub"
AIHUB_STARTUP_TENANT_ACCESS_RULES=""
AIHUB_TENANT_DEFAULT_ACCESS_EXCLUDED_MODELS="text-generation/Apertus-70B-Instruct-2509"

# Agent blueprints a new tenant's ceiling grants. Every other blueprint stays hidden from that
# tenant until a sysadmin grants it.
AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES="LLMWrappingAgent,FewShotAgent,RAGAgent,UniversalAgent"

# Roles given to a tenant's first member and to later members of tenants created before this release
AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES='AIHubAdmin,AIHubUser'
# Later members of tenants created from now on receive AIHubTenantUser (see Default Roles)
AIHUB_USER_SIGNUP_REGULAR_USER_ROLES='AIHubUser'
```

The default roles and the signup settings are described in
[Default Roles and New-User Role Assignment](../../11_access_management/3_default_roles/).

### What a new tenant starts with

A tenant created with no explicit rules does not get a wildcard. Its ceiling is derived, and the two curated families
behave differently:

**Models** are read from the live gateway roster. A capability with nothing excluded collapses to a wildcard
(`aihub.user.model.embedding.>`), so models added to it later reach new tenants unattended. A capability holding an
exclusion enumerates its survivors instead.

**Agents** are named from a configured list — the standard blueprint set. Every other blueprint stays hidden from that
tenant: it is absent from Admin → Agents rather than shown and refused, because the blueprint list is filtered by the
same per-class rules. One rule is granted per class, the bare `aihub.admin.agent.<Class>`, which is what creating an
assistant is guarded on.

What the tenant gets is the blueprint, not the assistants already built from it. Assistants are stored in one collection
shared by the whole deployment, so `aihub.admin.agent.<Class>.>` would mean every assistant of that type anywhere —
including other tenants'. A new tenant therefore starts with its four blueprints and an empty assistant list, and each
assistant it creates is added to its own ceiling as it is created. Granting a tenant one specific assistant that already
exists stays a deliberate act: tick that assistant's own row in the tenant editor.

The Universal Agent in that list is also what gives a new tenant its
[default assistant](../2_creating_tenants/#the-default-assistant). A tenant whose ceiling grants the Universal Agent
blueprint gets one, and one whose ceiling does not, because it was emptied or the class was unticked, gets none. The
blueprint rule alone does not reach the assistant, since it is one token shorter than the assistant's rule, so the
tenant's ceiling also gets `aihub.admin.agent.UniversalAgent.<assistant id>` (or the user rule, if the ceiling grants
the blueprint only at user level). A ceiling that already reaches every assistant, such as `aihub.admin.>`, is left as
it is. Deployments that set `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES` themselves keep their list, and their new
tenants get no default assistant unless it names `UniversalAgent`.

**Knowledge** follows the same reasoning. The tenant gets `aihub.admin.knowledge`, which is what creating a knowledge
database is guarded on, and no existing database. Databases are also stored deployment-wide, so
`aihub.admin.knowledge.>` would hand the tenant every other tenant's knowledge. Each database a tenant creates is added
to its own ceiling as `aihub.admin.knowledge.<db>` plus `aihub.admin.knowledge.<db>.>` — the second form covers every
folder in it, including folders a sync or ingestion pipeline creates later — and the creator gets a `Knowledge<Db>Admin`
role holding the same two rules to hand on to others. A database created by a sysadmin outside any tenant, and the
legacy `defaultknowledge` / `sharedknowledge` databases, reach a tenant only once the sysadmin ticks them in its tenant
editor.

**Processes** follow the same reasoning. The tenant gets `aihub.admin.process`, which is what creating a process
instance is guarded on, and no existing instance. Instances are stored deployment-wide too, so `aihub.admin.process.>`
would let the tenant list, start, edit and delete every other tenant's processes. Each instance a tenant creates is
added to its own ceiling as `aihub.admin.process.<Class>.<id>`, and the creator gets a `ProcessAdmin.<Class>.<id>` role
holding that rule. Deleting the instance removes both.

Tenants configured before this change still carry `aihub.admin.process.>` and therefore still reach every instance; the
platform cannot tell which tenant built which, so it does not narrow them on its own. At startup it only adds the bare
`aihub.admin.process` root next to every `aihub.admin.process.>` it finds, in ceilings and roles alike, so creating an
instance keeps working. To scope such a tenant, replace its process wildcard in the tenant editor with the instances it
owns.

Agents use an allow list where models use exclusions because the two rosters differ in kind. Model names vary between
CPU and GPU deployments, so a fixed list would leave a GPU tenant with no chat model. Agent class names are fixed at
build time, and the discovered-class roster is still empty when the startup tenant is seeded at first boot — an
exclusion would have nothing to subtract from and would grant that tenant no agents at all.

Both settings are seeds, read once while the ceiling is computed. Afterwards the tenant's stored rules are the only
authority, so granting a further blueprint or model is an ordinary access-rule edit in the tenant editor — no redeploy,
and the setting has no say in it. Existing tenants are untouched and keep whatever ceiling they already have.

## Sysadmin access

Users with the Keycloak realm role `AIHubSysAdmin` receive implicit admin access to every tenant and every resource. The
tenant and role checks described above are bypassed, and a sysadmin is treated as an admin everywhere.

The bypass comes only with a login or the static `SUPERUSER_TOKEN` described below. An API token that a sysadmin issues
does not carry it: the token acts with the roles its owner holds in the tenant, within the tenant's access rules, and
the sysadmin endpoints refuse it. See [API Tokens](../../18_api/5_api_tokens/) and
[ADR: User-issued API tokens carry no sysadmin bypass](/arc42/decisions/2026_12_14_user_issued_api_tokens_carry_no_sysadmin_bypass.md).

Sysadmins can also act without a tenant context, which enables cross-tenant endpoints such as the tenant administration
UI. Every sysadmin is a real Keycloak user with a real user id, so their actions remain traceable in Langfuse and they
appear in tenant member listings like any other user.

Assign the `AIHubSysAdmin` realm role in Keycloak directly or via identity provider mappers. The platform also seeds a
dedicated Superuser account from `SUPERUSER_EMAIL` / `SUPERUSER_PASSWORD` (the username is seeded equal to
`SUPERUSER_EMAIL`, so this account logs in with its email) and materializes `SUPERUSER_TOKEN` as a bearer token for that
user so internal services can call the API without a browser session.

Use sparingly — sysadmin access exists for platform administration, not day-to-day operations.

## Access matrix (sysadmin)

The **Access matrix** page of Tenant Administration (`/access-matrix`) lists every resource of the instance against up
to seven active tenants at a time. Each cell shows the tenant's effective access: **none**, **user** or **admin**, as a
dash, a user icon or a crown, explained by the legend above the table. Hovering a cell names the tenant and the level
and, in the words of the tenant's "What these rules grant" view, what that level allows ("Use", "Configure & delete",
...). The page is read-only; change access in the tenant's own settings. Only `AIHubSysAdmin` users can open it.

Each tenant is evaluated on its own access rules, never as a sysadmin. Only active tenants become columns: a tenant
without a Keycloak group (orphaned) or without metadata (unconfigured) is left out. New services, agents, processes,
knowledge databases and models appear without any configuration, because the page reads them live.

**Tenants.** The page opens on the first seven active tenants by name. The tenant filter lists every active tenant and
takes up to seven; the matrix is reloaded with the new choice when the list closes, or at once when you remove a tenant
from the closed filter, and the rows you opened stay open. The limit keeps the page responsive: the server evaluates
every row of the instance once per tenant column, so the wait grows with every tenant added, and a matrix of dozens of
tenants is also too wide to compare by eye.

**Layout.** The rows are grouped like a tenant's "What these rules grant" view: one section per service, in label order,
with the service's capabilities beneath it, then its agent types, knowledge databases, process types or model
capabilities, and under those the profiles, folders, processes and models. Sections are open when the page loads; the
types, databases and capabilities beneath them are closed and show how many entries they hold. **Expand all** and
**Collapse all** open or close every level. Each row shows the rule it checks on the right, without the leading
`aihub.user.` or `aihub.`, so an admin rule reads `admin.…` (hover it for the full rule). The search matches a row's
name, its technical name or its rule, ignoring the `aihub.user.` / `aihub.admin.` prefix, from three characters on; it
keeps the parents and contents of every match and opens the parents. The section filter is the filter by resource type,
and the tenant filter picks the columns.

**What each row checks**

| Row                                                                  | Rule checked                                                                                                                                                                                                                                                                          |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Service (section row)                                                | `aihub.user.service.<name>`. Shows admin only if the service has routes for service administrators.                                                                                                                                                                                   |
| Capability under a service (memory, own files, create a database...) | The route's own rule. A rule starting with `aihub.user.` never shows more than user.                                                                                                                                                                                                  |
| Agent type                                                           | Admin when `aihub.admin.agent.<type>` matches (profiles may be created). Otherwise user when any rule beneath the type matches (the type is listed).                                                                                                                                  |
| Agent profile                                                        | `aihub.user.agent.<type>.<id>`                                                                                                                                                                                                                                                        |
| Process type                                                         | No cells of its own: access is granted per process. Shows how many of its processes each tenant holds. Creating processes is the section's "Create instances" row.                                                                                                                    |
| Process                                                              | `aihub.user.process.<type>.<id>`                                                                                                                                                                                                                                                      |
| Knowledge database                                                   | Admin when `aihub.admin.knowledge.<database>` matches ("Manage": configure the database, add folders, delete it), otherwise none. Never user: reading is granted per folder, so a tenant that may read every folder still shows **none** here; the folder rows show what it may read. |
| Knowledge folder                                                     | `aihub.user.knowledge.<database>.<folder>`                                                                                                                                                                                                                                            |
| Model capability                                                     | No cells of its own: no rule covers a whole capability. Shows how many of its models each tenant may use.                                                                                                                                                                             |
| Model                                                                | `aihub.user.model.<capability>.<name>`. A model is either usable or not, so it never shows more than user.                                                                                                                                                                            |

**Service gates.** Every route first checks the gate of its service, as yes or no, and then its own rule (see
[Service-level permissions](#service-level-permissions)). The matrix follows that:

- The section row of a service shows its own gate. A closed gate there does not empty the rows beneath it: a model is
  used through Chat (`openai`), not through the AI Models service, and a chat-capable profile through Chat as well.
- When every gate in front of a resource is closed, the cell shows **none** and is marked **blocked** (⊘). If the rules
  grant more, the cell shows that level dashed in orange, so a grant that the service gates cancel stands out from a
  plain "no access". The tooltip names the closed services.
- An open gate never lowers the level. One exception: a gate in front of user routes only gives no more than **user**
  while the service that administers the resource is closed. The cell then shows **user**, marked blocked, and the
  tooltip says what the rules would grant.
- A resource can be reached through more than one service. Agent profiles that can chat are also reachable through
  `openai` (the OpenAI-compatible chat API); knowledge folders through `file` (their source documents). Models count as
  usable only through `openai`, the service that calls them. The `model` gate only filters the model pickers, and
  choosing an embedding model for a knowledge database is part of the `knowledge` service.

A row whose name cannot be written in an access rule (for example a folder name with a dot) is listed with a warning and
no cells, because no tenant can be granted access to it. When the model gateway cannot be reached, the models are left
out and the page says so; every other row is still correct.

::: warning Paths the matrix cannot show
The bot integrations (Teams, Slack) and OpenWebUI's own model and knowledge visibility check the resource rule without
any service gate. A tenant whose cell is marked blocked can therefore still reach the resource there.

Agents read knowledge folders without a service gate too, and only the folders their profile lists: an agent's knowledge
tools read those of them the asking user may read, and a RAG or namespace-selection profile without "Restrict to the
user's access" reads them without checking any folder rule. A folder cell marked blocked therefore means that users
cannot open the folder directly (browse, search, source documents), not that no agent reads it.
:::

## Copying access rules between tenants (sysadmin)

A tenant's overview page in the sysadmin UI has **Export access rules** and **Import access rules**. Export downloads
`<tenant-id>-access-rules.yaml`: the tenant's name, its tenant-level rules and every role with its name and rules. Role
descriptions, members, role assignments and usage limits are not part of the file.

```yaml
tenant_name: Pilot Basel
tenant_rules:
- aihub.user.agent.>
roles:
- name: Finance
  rules:
  - aihub.user.knowledge.finance.>
```

Import reads such a file into a tenant (another one, or the same tenant on another instance). The dialog names the
**Source** (the tenant in the file, or the file name when it has none) and the **Destination** (the open tenant), and
lists the tenant rules and every role with their rules. For each rule it shows whether the source and the destination
have it, and what the import may do:

| Source      | Destination | Import action                        |
| ----------- | ----------- | ------------------------------------ |
| Present     | Not present | **Add** (preselected) or **Skip**    |
| Not present | Present     | **Remove** or **Skip** (preselected) |
| Present     | Present     | No change                            |

The list starts with **Changes only**; **All** also shows the rules and roles that stay as they are. **Add all** and
**Skip all** on a new role set every rule in it, and a new role whose rules are all skipped is not created. Left as they
start, the choices never remove a rule. Nothing is written until **Import**, and **Cancel** leaves the tenant as it was.

An import never deletes a role and never changes a description; a role it creates starts without one. A file exported
before descriptions were left out is rejected at its first `description` line: export it again, or delete those lines.
Roles that only the destination has are listed as **Kept as is**, and so are the tenant rules when the file has no
`tenant_rules` section.

The dialog warns when a role rule it adds would have no effect because the tenant rules do not allow it, when an admin
rule would give only user access because the tenant rules allow no more, and when removing a tenant rule also ends
access for roles. A collapsed record shows how many warnings it holds.

The rules that grant a tenant its own default assistant name an agent profile created for that tenant only. Export
leaves them out, and import always keeps the target tenant's own.

A file with a rule that breaks the rules below, a reserved or repeated role name, or invalid YAML is rejected as a
whole, and the message names the line, for example `Line 14: invalid access rule 'aihub.foo bar'.` So is an import that
names a role or rule the file and the tenant do not offer. Only sysadmins can export or import, because only they may
change a tenant's tenant-level rules.

## Validation rules

::: warning Access Rule Format Requirements
When creating access rules:

**Required format**:

- Must start with `aihub.user.` or `aihub.admin.`
- Only lowercase letters, numbers, dots, hyphens, underscores, `*`, `>`
- Multi-level wildcard `>` only at the end

**`>` does not match its own root**:

`aihub.admin.knowledge.>` matches `aihub.admin.knowledge.hr-docs` but **not** the bare `aihub.admin.knowledge` — `>`
requires at least one further segment. Some permissions are guarded on a bare root precisely because the resource does
not exist yet: creating a knowledge database is checked against `aihub.admin.knowledge`, since a database that has not
been created cannot be named by a rule. A rule set that should cover both has to carry both forms, which is why
`AIHubKnowledgeAdmin` is seeded with `aihub.admin.knowledge` *and* `aihub.admin.knowledge.>`, and `AIHubProcessAdmin`
with `aihub.admin.process` *and* `aihub.admin.process.>`. This applies to tenant ceilings as much as to roles: a ceiling
holding only the `.>` form caps the root permission away from every role in the tenant. The reverse holds one level
down: `aihub.admin.knowledge.hr-docs` alone does not reach the folder `aihub.admin.knowledge.hr-docs.policies`, which is
why a newly created database is granted with its `.>` form too.

**Prohibited**:

- Uppercase letters
- Special characters other than `.`, `-`, `_`, `*`, `>`
- `>` in the middle of a rule

The system validates rules when creating or editing tenants and roles. Invalid rules trigger an error with the specific
problem.
:::

## Common patterns

### Broad platform access

```
aihub.admin.>
```

Full admin access to everything. Use for sysadmin tenants.

### Service administrators

```
aihub.admin.service.user
aihub.admin.service.role
aihub.admin.service.tenant
```

Can manage users, roles, and tenants but not other services.

### Department access

```
aihub.user.agent.department-finance.*
aihub.user.knowledge.finance-docs.>
aihub.user.process.finance-workflows.*
```

Access to finance-specific resources only.

### Read-only access

```
aihub.user.agent.>
aihub.user.knowledge.>
```

Can view and use agents and knowledge but cannot create or modify.

### Power user

```
aihub.user.>
aihub.admin.agent.<department>.*
aihub.admin.knowledge.<department>-docs.>
```

User access everywhere, admin access only to department resources.

## Debugging access issues

::: details Troubleshooting Checklist
When troubleshooting, check these in order:

1. **Tenant selection**: Verify the user selected the intended tenant
2. **Tenant boundary**: Confirm the tenant's access rules include the resource
3. **User membership**: Verify the user belongs to the tenant
4. **Role assignment**: Check the user has roles in that tenant
5. **Role rules**: Review what those roles permit
6. **Service access**: Verify service-level permission exists
7. **Access matrix**: Compare the tenant's column with others in Tenant Administration → Access matrix

The platform returns detailed error messages indicating which permission failed. Use this to identify the missing rule.
:::

## Performance notes

Access checking is optimized:

- Rules are compiled once per request
- Multiple permission checks for the same user reuse the compiled rules
- Complex wildcard patterns have minimal performance impact
- Role changes take effect immediately without cache delays

Switching tenants triggers a full cache invalidation in the frontend, causing data to be refetched.
