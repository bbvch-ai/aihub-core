---
title: API Tokens
description: Generate, scope, review and revoke personal API tokens to authenticate REST API requests.
---

# API Tokens

Calling the REST API from a script, integration, or command line requires a bearer token. Rather than reusing the
short-lived JWT from your browser session, you create a long-lived personal token (prefixed `sk-`) that authenticates as
your own user, with your own permissions. A token works in every tenant you belong to, until it expires or you revoke
it. A [scope](#limit-what-a-token-reaches) can narrow it to particular agents, knowledge databases or services.

::: info System administrators
A token never carries the `AIHubSysAdmin` role. If you are a system administrator, your token has only the roles you
hold in the tenant it acts in, and system administration functions, such as the system administration API at
`https://sysadmin.<domain>/api/v1`, refuse it. Log in to use them.
:::

## Manage tokens in the admin interface

Open **API Tokens** from the service menu of the admin interface. The page lists your tokens, newest first, including
expired ones:

| Column    | Meaning                                                                                       |
| --------- | --------------------------------------------------------------------------------------------- |
| Name      | The name you gave the token when you generated it.                                            |
| Created   | When the token was generated.                                                                 |
| Expires   | The expiry date, tagged Active, Expires soon (within seven days), or Expired.                 |
| Last used | When the token last authenticated a request, accurate to about five minutes, or "Never used". |

### Generate a token

1. Click **Generate token**.
2. Enter a name that tells you later what uses the token, for example the script or integration.
3. Choose how long the token stays valid: 30 days, 90 days, 6 months, 1 year, or a custom date.
4. Click **Generate**.

A token generated here has full access: it reaches everything you can. To limit a token to particular agents or
knowledge, create it [through the API](#manage-tokens-through-the-api) with a scope.

::: danger Copy the token immediately
The token value is shown only once, in the dialog that opens after generating it, and no page or endpoint returns it
again. Copy it before you close the dialog. If you lose it, revoke it and generate a new one.
:::

### Revoke a token

Click the trash icon in the token's row and confirm. Revoking deletes the token permanently and immediately invalidates
any client still using it. Revoke a token as soon as you suspect it has leaked, and revoke tokens you no longer use.

## Use the token

Send the `sk-` token as a bearer credential on every API request:

```bash
curl https://<your-deployment>/api/v1/active/agents/instances \
  -H "Authorization: Bearer sk-..."
```

`active` in the path resolves to your active tenant. To act in another tenant you belong to, put its id there instead.

This call returns the agents you may use one page at a time: 20 per page unless you pass `page_size` (at most 100), and
`page` picks the page, starting at 1. The response carries the agents under `instances`, plus `total`, `total_pages` and
the number of agents per agent class in `instance_counts`. Each entry holds what a list shows; for an agent's full
configuration, call `GET /api/v1/active/agents/classes/{agent_class}/instances/{agent_id}`. `online`, `agent_class` and
`search` (part of the name) narrow the list.

## Manage tokens through the API

The page above is a client of the same endpoints, which scripts can call directly. Creating a token through the API
needs a credential to begin with, so the first one is easiest to generate in the admin interface.

| Operation | Endpoint                                       |
| --------- | ---------------------------------------------- |
| Create    | `POST /api/v1/{tenant_id}/tokens/`             |
| List      | `GET /api/v1/{tenant_id}/tokens/`              |
| Revoke    | `DELETE /api/v1/{tenant_id}/tokens/{token_id}` |

The create endpoint takes a name of 1 to 100 characters, an expiry date that must be a future ISO-8601 datetime, and
optionally a [scope](#limit-what-a-token-reaches), which defaults to full access (`["aihub.admin.>"]`):

```json
{
  "name": "hr-bot-script",
  "expiry_date": "2027-12-31T23:59:59Z",
  "scope": ["aihub.user.service.openai", "aihub.user.agent.RAGAgent.hr-bot"]
}
```

A `201` response contains the token value, the only response that ever does:

```json
{
  "id": "...",
  "name": "hr-bot-script",
  "expiry_date": "2027-12-31T23:59:59Z",
  "scope": ["aihub.user.service.openai", "aihub.user.agent.RAGAgent.hr-bot"],
  "token": "sk-..."
}
```

The list endpoint returns each token's `id`, `name`, `created_at`, `expiry_date`, `last_used_at` and `scope`, but never
the token value. Revoking a token that does not exist or belongs to someone else answers `404`.

Only your login or a token with full access can create tokens. A scoped token is refused with `403`, so a leaked narrow
token cannot create a wider one for itself. A scoped token whose scope includes `aihub.user.service.token` can still
list and revoke your tokens.

::: details Create a token from the Swagger UI without the admin interface
The Swagger UI at `https://<your-deployment>/api/v1/docs` accepts the access token your browser holds after you log in.

1. Open the browser developer tools, switch to the Network tab, and click any request to the API.
2. Under the request headers, find `Authorization: Bearer eyJ...` and copy the value after `Bearer `.
3. In the Swagger UI, click Authorize, paste the value into the HTTPBearer field without a `Bearer ` prefix, and click
   Authorize, then Close.
4. Find `POST /api/v1/{tenant_id}/tokens/` (Create API Token), click Try it out, set `tenant_id` to `active`, provide
   the request body above, and click Execute.

Copy the access token, not the id token. The API validates the `account` audience, which only the access token carries;
an id token (for example from the `oidc.user:...` entry in local storage) fails with `401 ... Invalid token`.
:::

## Limit what a token reaches

A token's scope is a list of access rules, written in the same
[format as a role's rules](../../16_multi_tenancy/4_access_control/#access-rule-format). A request is allowed only where
your roles, the tenant and the scope all allow it. A scope can therefore narrow what a token reaches but never widen it:
the token never reaches more than you can, and it loses access to an agent or database on its next request once you do.

The scope `aihub.admin.>` is full access, so the token reaches everything you can. Tokens generated in the admin
interface, tokens created through the API without a scope, and tokens created before scopes existed have full access.

### Include the services the token calls

Every endpoint belongs to a [service](../../16_multi_tenancy/4_access_control/#service-level-permissions), and a request
needs the service's rule in the scope as well as a rule for the resource it reaches:

| Service rule                   | Endpoints                                     |
| ------------------------------ | --------------------------------------------- |
| `aihub.user.service.openai`    | The OpenAI-compatible API under `/openai`     |
| `aihub.user.service.agent`     | Agent endpoints under `/agents`               |
| `aihub.user.service.knowledge` | Knowledge databases under `/knowledge`        |
| `aihub.user.service.thread`    | Threads under `/threads`                      |
| `aihub.user.service.event`     | The live event stream at `/events/ws`         |
| `aihub.user.service.token`     | Listing and revoking your tokens at `/tokens` |

A request that leaves its service out of the scope is refused with `403`, even when the scope names the resource.

### Examples

| Scope                                                            | Reaches                                                                                                                                 |
| ---------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `aihub.user.service.openai`, `aihub.user.agent.RAGAgent.hr-bot`  | Chats with the `hr-bot` instance of `RAGAgent` through the OpenAI-compatible API, without its knowledge: see [Agent runs](#agent-runs). |
| `aihub.user.service.agent`, `aihub.user.agent.RAGAgent.hr-bot`   | The agent endpoints of that one instance.                                                                                               |
| `aihub.user.service.knowledge`, `aihub.user.knowledge.manuals.>` | Lists and browses the `manuals` knowledge database, and no other.                                                                       |
| `aihub.user.>`                                                   | Everything you can use, but no administration, even if you administer the tenant.                                                       |
| `aihub.admin.>`                                                  | Everything you can reach, as when you are logged in.                                                                                    |

### Threads and live events

A scoped token reads, continues and changes a thread only when every agent in it lies within the scope: the agents added
to the thread and those that answered in it, such as an agent you switched to mid-chat or a sub-agent another agent
called. Thread lists leave the other threads out. A token scoped to an agent that delegates to sub-agents therefore
needs the sub-agents in its scope as well.

The live event stream at `/events/ws` needs `aihub.user.service.event` and sends a scoped token only the events of the
threads it could read.

### Agent runs

A run that a scoped token starts stays within the scope, and so does every run it hands work to:

- It searches only the knowledge the scope names, even when the agent is configured with more. An agent whose knowledge
  lies entirely outside the scope says that no knowledge is available.
- It calls only the agents the scope names. A call to any other agent fails with a message naming that agent, and a
  model that picks agents as tools is offered only those in the scope.
- It reads and stores your memory only when the scope holds `aihub.user.memory.user`, and reads the organization's
  memory only when it holds `aihub.user.memory.organization`.

A token for chatting with an agent therefore names the knowledge the agent should search, and the memory it should use,
next to the agent itself:

```text
aihub.user.service.openai
aihub.user.agent.RAGAgent.hr-bot
aihub.user.knowledge.policies.>
aihub.user.memory.user
```

The scope does not limit the model the agent is configured with, web search and web fetch, the code sandbox, or tools
that sign in to another service with credentials of their own. A follow-up in a thread that was answered under a
different scope does not reuse the sources found for the previous answer.

A personal [schedule](../../5_agents/17_schedules/) that a scoped token saves keeps the scope: every one of its runs
stays within it, also after the token is revoked or expires. Saving the schedule again, through the API or on the
Schedules page, gives it the scope of that save instead, and a login has none.

The run's trace in Langfuse carries the tag `token-scoped` and the scope as `token_scope` metadata. A token with full
access (`aihub.admin.>`) starts runs exactly as a login does.

The superuser token that operators configure for internal services (`SUPERUSER_TOKEN`) has no scope and is not affected.
