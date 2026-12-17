# User-Issued API Tokens Carry No Sysadmin Bypass

## Context

ADR `2026_04_15_sysadmin_implicit_admin_access` makes `UserIdentity.is_sys_admin` the one authorization bypass: a
principal holding the `AIHubSysAdmin` realm role gets `ACCESS_ADMIN` on every check, and `sys_admin_user()` admits them
to the sysadmin plane (tenant lifecycle, branding, the tenant access matrix, every tenant's LLM spend).

`TokenAuthHandler` derived the flag from the token owner's realm roles for every bearer token. Two kinds of token go
through it:

- the static `SUPERUSER_TOKEN`, which internal services (OpenWebUI, RAG, images, audio, the external document loader,
  the Langfuse provisioner) call the API with; and
- tokens users issue for their own scripts on the token page (#569) or through `POST /tokens`.

A token of the second kind is a long-lived secret that sits in scripts, CI variables and shell histories. When a
sysadmin issued one, it unlocked the whole platform, although scripts rarely need the sysadmin plane and a sysadmin who
does can log in. Issue #2651 gives every user-issued token a scope; its first step is that such a token never carries
the bypass.

## Decision Drivers

- **A leaked script token should not be a platform takeover.** Its damage should stop at what its owner may do inside
  their tenants.
- **Internal services must keep working unchanged.** They authenticate with the static token and rely on its sysadmin
  reach.
- **One credential type, one rule.** The flag should follow from what kind of token it is, not from a per-token setting
  someone has to remember.
- **The bypass stays a single short-circuit.** ADR `2026_04_15_sysadmin_implicit_admin_access` asks that it not be
  scattered through the code.

## Decision

**`TokenAuthHandler` sets `is_sys_admin` only for a static token (`BearerToken.is_static`), from its owner's
`AIHubSysAdmin` realm role. A token a user issued never sets it, whoever its owner is.**

- A sysadmin's own token is held to the roles they hold in the tenant it acts in, under that tenant's ceiling, like
  anyone else's. `sys_admin_user()` refuses it, so it cannot reach sysadmin-api or the sysadmin routes of the main API.
- The realm roles are only fetched for the static token, so a user-issued token costs one Keycloak call fewer.
- `is_static` is set by `BearerToken.upsert_static_token`, which the API runs at every startup for `SUPERUSER_TOKEN`.
  The token endpoints can neither create nor list nor revoke a static token (#569), so a user cannot obtain one.
- Logins (JWT) are unchanged: a sysadmin who needs the sysadmin plane uses their login.

## Considered Alternatives

### Rejected: an opt-in sysadmin flag on the token

The owner would tick "include sysadmin" when issuing a token. It keeps the leak risk for every token where the box was
ticked "just in case", and adds a field the scope of #2651 would have to reason about. Scripts for the sysadmin plane
are deployment tooling, which already holds the static token.

### Rejected: a sysadmin scope rule

Expressing the bypass as a rule such as `aihub.sysadmin.>` in the token's scope would make it a second, rule-shaped way
into the bypass, against the single short-circuit ADR `2026_04_15_sysadmin_implicit_admin_access` asks for.

## Consequences

### Positive

- A leaked user-issued token can do at most what its owner may do as a tenant member.
- Internal services and OpenWebUI keep working without any configuration change.

### Trade-offs

- **Breaking for scripts that used a sysadmin's personal token on the sysadmin plane.** They get
  `403 Forbidden: Requires the AIHubSysAdmin role.` and must use a login's access token or the deployment's
  `SUPERUSER_TOKEN`.
- A sysadmin holding no role in a tenant gets nothing there through their token, where their login gets admin access.

### Related Decisions

- `2026_04_14_superuser_via_keycloak_realm_role`: the static token is bound to the seeded superuser.
- `2026_04_14_opaque_api_token_format`: one verification path for static and user-issued tokens.
- `2026_04_15_sysadmin_implicit_admin_access`: the bypass this ADR narrows for user-issued tokens.
