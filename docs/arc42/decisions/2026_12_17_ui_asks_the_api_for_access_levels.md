# The UI Asks the API for Access Levels

## Context

Before this change, the admin UI could not ask whether the current user may do something. A page either loaded or
failed. A create button the user's roles do not cover was shown anyway, and the user found out from a 403 after
submitting. Pages that did adapt read single flags such as `ServiceDto.user_is_admin`. Issue #1777 added
`POST /{tenant_id}/my-account/access-levels`, which resolves up to 100 permission templates for the caller through
`AccessChecker.from_user`, the call every route guard makes. Issue #1778 builds the frontend primitives on top of it,
and #1779 to #1781 apply them across the UI.

The browser already holds a port of the rule matcher, `utils/accessRuleMatcher.ts`. It previews a role editor's draft
rules before they are saved.

## Decision Drivers

- **The backend stays in charge.** Access is decided by `AccessChecker`: the roles in the acting tenant, the tenant
  ceiling, the sysadmin bypass and an API token's scope (ADR `2026_12_14_api_token_scope_as_third_access_ceiling`). A
  hidden button must mean the route would refuse, no more and no less.
- **Cheap for component authors.** A check per button must not cost a request per button.
- **Fresh enough.** Role edits and tenant switches must show without a reload.

## Decision

**The UI decides what to show by asking the API for the user's level on each permission template, never by evaluating
rules in the browser. All checks made within one task go out as one request.**

- `useCanAccess(template, level)` keeps each template as its own Pinia-Colada query
  (`['tenant', id, 'access-level', template]`, five minutes). The query goes through `AccessLevelBatcher`, which
  collects the templates asked for within one task and sends them together, in chunks of 100. A page whose components
  each check one template costs one call, and a template checked on one page is answered from the cache on the next.
- `v-can` hides an element like `v-show`. `<CanAccess>` renders its content or a `#fallback` slot and leaves out what it
  hides, so that content never mounts.
- A check is false until its answer arrives. Tenant switches and role mutations already invalidate the whole query
  cache, so no extra invalidation is needed.
- The endpoint itself requires no service rule from roles, so a user without any access gets `none` everywhere instead
  of a 403 the UI could not interpret.
- A malformed template makes the API refuse the whole request with a 422. The batcher then asks for each template on its
  own, so only the malformed check fails.

## Considered Alternatives

### Rejected: send the user's rules to the browser and match them there

`accessRuleMatcher` could answer every check without a request. But it matches rule strings only. It knows nothing of
the tenant ceiling, the sysadmin bypass, OpenWebUI's signed headers or a token's scope, and every change to
`AccessChecker` would have to be repeated in TypeScript. A UI that disagrees with the guards hides what the user may do,
or shows what they may not.

### Rejected: one query per page or service with a declared list of templates

Each service would list its templates up front and fetch them in one call. This is how the issue discussion first put
it. It is one call per page too, but every new button means editing the list, and a template shared by two services is
fetched twice. Batching per task gives the same single call with no list to maintain.

## Consequences

### Positive

- What the UI hides matches what the routes refuse, including every limit `AccessChecker` adds later.
- Components check access in one line, without fetching by hand.

### Trade-offs

- **Controls appear late.** On the first visit a gated control shows after one round trip. Within the five-minute cache
  it shows at once.
- **A role change made elsewhere shows within five minutes.** Changes made in this browser show at once.
- **The UI hides, the API enforces.** Hiding is a convenience, never a security boundary. Every route keeps its guard.

### Related Decisions

- `2025_12_25_local_role_management`: the rule grammar and the tenant ceiling.
- `2026_04_15_sysadmin_implicit_admin_access`: the sysadmin bypass the answers include.
- `2026_12_14_api_token_scope_as_third_access_ceiling`: the token scope the answers include.
