# packages/sysadmin-api - System Administration API (AGPL-3.0-or-later)

**Purpose**: FastAPI service for system-administrator-only operations. Multi-tenant management lives here. Runs as a
separate Docker image on `sysadmin.${DOMAIN}/api/v1/*`.

**License**: AGPL-3.0-or-later. Network-copyleft: if you offer a modified version as a hosted service, you must publish
the source. The package's `LICENSE` is the authoritative source for terms.

## Scope responsibility

`sysadmin-{api,web}` owns its administration API and UI. Access capabilities, presets, default tenant rules and the
access matrix proxy to `packages/api`, which owns the deployed platform catalog and resource connections.
The SDK composability rule is — pick the UI components you want from
`@swiss-ai-hub/web` (via Nuxt Layer extension), then mount the API controllers backing them on sysadmin-api. Expand the
runner's lifespan if those controllers need more infra.

### Code ownership rules

Code that lives in this package (must require sysadmin role + be sysadmin-only):

- Tenant lifecycle management (`TenantAdminController` — list / get / create / update / delete tenant metadata).
- The read-only tenant access matrix (`GET /admin/tenants/access-matrix`, sysadmin-web `/access-matrix`). The route
  lives on `TenantAdminController`, but the matrix is built on the main API
  (`AccessController.get_tenant_access_matrix`, sysadmin-only), because only it serves every controller and reaches the
  model gateway. `PlatformAccessProxy` forwards the caller's token with the `active` slug, the optional `tenant_ids`
  query and a 30 s timeout of its own; the 7-tenant limit is the main API's, whose 422 passes through. Mounted before
  `get_tenant()`, whose `/{tenant_id}` route would otherwise take `access-matrix`.
- Open WebUI mod installation (`OpenWebuiModController` — bounded ZIP inspection, compilation and replacement).
  Installation validates without executing uploaded code. The shared catalog holds one installed package per ID;
  tenant settings store enablement and values, independently of package installation. Runtime activation is separate.
- Private Open WebUI worker delivery (`OpenWebuiModInternalController`) serves committed global settings and immutable
  archives, and accepts expiring worker heartbeats. It authenticates the shared SCIM bearer token and is excluded from
  public ingress and OpenAPI. Global desired and committed snapshots share one Mongo CAS record; saving startup changes
  does not activate them until the explicit restart action commits a new startup epoch. After committing changes,
  SysAdmin publishes a Redis notification without configuration data. Successful restart retries notify again without
  advancing the epoch. Notification failure does not undo the commit; workers recover missed changes through periodic
  fetches.
- Tenant branding (`TenantBrandingAdminController` — `GET`/`PATCH /admin/tenants/{tenant_id}/branding`,
  `PUT`/`DELETE …/branding/{logo|favicon}`). Branding is its own entity, never written through `TenantMetadataEntity`
  (whose saves re-sync OpenWebUI). See ADR `2026_11_30_tenant_branding_as_runtime_theme_preset`.

Code that does NOT live here (lives in `packages/api`):

- Anything reused by main API too — including controllers that sysadmin-api also mounts.
- Agent / process runtime, knowledge, threads, events — platform runtime stays in `packages/api`.

### Runtime mount policy

`main.py` mounts a curated subset of `packages/api` controllers (imported via the public `swiss_ai_hub.api` interface)
so sysadmin-web's inherited `@swiss-ai-hub/web` composables resolve same-origin against sysadmin-api. Currently:

| Controller                                   | Powers (inherited composables / pages)                               |
| -------------------------------------------- | -------------------------------------------------------------------- |
| `MyAccountController.get_my_identity()` only | `sysadmin.global.ts` role gate (replaces the old `WhoamiController`) |
| `MyTenantController.get_my_tenants()` only   | `useTenantMemberships` — "Not a member" tag on tenant cards          |
| `UserController`                             | `useUsers`, `useUser`                                                |
| `RoleController`                             | `useRoles`, `useCreateRole`, `useUpdateRole`, `useDeleteRole`        |
| `AuthProviderController`                     | `useAuthProviders` on inherited `/auth/login`                        |
| `BrandingController` default + images only   | `useDefaultBranding` on inherited `/auth/login`, branding images     |

The controllers' own permission templates (`user_with_permission(aihub.admin.service.X)`) plus the sysadmin
short-circuit (ADR `2026_04_15_sysadmin_implicit_admin_access`) keep the auth model coherent — sysadmins implicitly hold
`ACCESS_ADMIN` in every tenant they are a member of, so they can hit these endpoints on sysadmin-api just like on main
API. Membership itself is not implied by the role: tenant-scoped routes reject a sysadmin whose Keycloak account is not
in `/tenants/<tenant_id>` with a 403 (`TokenAndOauth2Handler` passes that 403 through instead of folding it into its
combined 401), and sysadmin-web's users and roles pages turn that 403 into a "not a member" notice.

`MyAccountController.get_my_account()` is deliberately NOT registered here: it returns an access matrix enumerated from
`runner.controllers`, which on sysadmin-api would be a misleadingly narrow slice of the platform surface. The
`is_sys_admin` field the middleware needs is on the identity DTO already (`get_my_identity` split).

Extend the mount list when adding inherited composables that hit endpoints not in the table above; extend the lifespan
(below) if those controllers depend on infra sysadmin-api doesn't yet wire.

## Folder structure

```
packages/sysadmin-api/
├── pyproject.toml
├── LICENSE                       # GNU AGPL-3.0-or-later
├── README.md
├── Makefile                      # lint, format, test, run-dev, run-prod
├── Dockerfile                    # Multi-stage uv-based build
├── swiss_ai_hub/sysadmin_api/
│   ├── __init__.py
│   ├── main.py                   # Production ASGI entry (swiss_ai_hub.sysadmin_api.main:app)
│   ├── sysadmin_runner.py        # Standalone runner (does NOT inherit ApiRunner)
│   └── routes/
│       ├── __init__.py           # Lazy public-interface exports
│       ├── access/               # Proxies to the main API: capability catalogue, presets, default rules, matrix
│       │   ├── sysadmin_access_controller.py
│       │   └── platform_access_proxy.py
│       └── tenant_admin/         # Controller + service + DTOs (moved from packages/api)
│           ├── tenant_admin_controller.py
│           ├── tenant_admin_service.py
│           └── dto/
└── tests/
    ├── conftest.py               # Mirrors packages/api conftest (db isolation, mocks)
    ├── access/                   # PlatformAccessProxy unit tests
    └── tenant_admin/             # Mirrors moved test files
        ├── test_sysadmin_gate.py
        ├── test_create_tenant_metadata.py
        ├── test_delete_tenant_metadata.py
        └── test_tenant_request_validation.py
```

## The standalone runner

`sysadmin_runner.py` defines `SysadminApiRunner`. It deliberately **does NOT inherit `swiss_ai_hub.api.ApiRunner`**. An
earlier attempt subclassed `ApiRunner` and overrode just the `lifetime_manager` property ("lite vs full lifespan"); that
proved fragile — the inherited `create_app` builds an MCP server and the override behaved differently under gunicorn
than in isolation. Inheriting a runner whose entire lifespan exists to wire
NATS/Milvus/Redis/S3/WebSocket/discovery/provisioners, only to suppress all of it, was the wrong abstraction.

`SysadminApiRunner` builds a plain `FastAPI` app mounted under `/api/v1` via Starlette, with CORS + `I18nMiddleware`. It
calls `OpenApiSchemaService.inject_tenant_id_into_openapi` (shared with `ApiRunner` via `packages/core`) so re-mounted
`TenantScopedController` routes get their `{tenant_id}` path parameter documented — without that hook, sysadmin-web's
generated SDK would type tenant-scoped paths as `path?: never` even though the URL template still contains
`{tenant_id}`, and rely on HeyAPI's loose runtime placeholder substitution to work at all. `mount()` matches
`Controller.mount(app, runner)`. It does **not**:

- build an MCP server (sysadmin-api has no MCP need)

**Lifespan:** MongoDB + NATS + Redis + S3 + AccessChangeHook (with an OpenWebuiProvisioner instance). Before connecting,
it runs `validate_new_tenant_later_member_roles` from `initialize_db.py`: tenants created here store
`AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES` from this container's own environment, which the api never sees.
The closure in `create_app()` captures the inner FastAPI app and stores `app.state.nc`, `app.state.redis` and
`app.state.s3_client` so the standard FastAPI dependencies resolve at request time. S3 stores private Open WebUI mod
archives, using the existing deployment credentials. This is intentionally a *medium* lifespan — enough to satisfy every
controller currently mounted (some declare `use_nats` / `use_redis` even if their hot path doesn't touch the clients,
since FastAPI resolves dependencies eagerly), but it deliberately omits Milvus / WebSocket / discovery
services / RPC responders / event subscribers. Extend it if a future mounted controller needs one of those — match the
source pattern in `packages/api/.../lifetime_manager.py`.

**Why AccessChangeHook is here too:** MongoEngine `post_save` / `post_delete` signals are per-process. Without this hook
connected on sysadmin-api, a role assignment made through sysadmin-web (which lands on sysadmin-api's
`UserController.assign_role`) would mutate `UserTenantRoleEntity` in Mongo but never notify OpenWebUI's SCIM mirror —
the OpenWebUI access grants would silently drift out of sync until the next mutation went through main API. sysadmin-api
builds its own `OpenWebuiProvisioner(redis=...)` instance and connects the hook. We deliberately do NOT call
`provisioner.provision()` — that's main API's idempotent startup responsibility; calling it twice would race.

## Entry point

`swiss_ai_hub.sysadmin_api.main:app` (gunicorn target). Deliberately a fully-qualified module path, **not** `app.main` —
`packages/api` ships its own `app/main.py`, and this image bundles `swiss-ai-hub-api`, so a bare `app.main` target is a
module-name collision footgun.

## Auth

Same Keycloak realm + same `aihub-frontend` client as `packages/api`. Every administrative endpoint must use
`Security(self.sys_admin_user())` from the `Controller` base class — this is the realm-role gate that returns 403 for
anyone without the `AIHubSysAdmin` Keycloak realm role. There is no per-tenant authorization on this plane — sysadmin
short-circuit (see `docs/arc42/decisions/2026_04_15_sysadmin_implicit_admin_access.md`) grants `ACCESS_ADMIN` to
sysadmins unconditionally.

The private `/internal/openwebui-mods` service endpoints instead require the configured `OPENWEBUI_SCIM_TOKEN` using
constant-time comparison. They never accept a user's realm role as a substitute for the service credential.

## Cross-package imports

This package depends on:

- `swiss-ai-hub-core` (Apache-2.0) — `AuthHandler`, `UserIdentity`, `Controller`, `KeycloakAdminService`,
  `TenantMetadataEntity`, `trace_fn`, infrastructure settings.
- `swiss-ai-hub-api` (Apache-2.0) — `ApiRunner`, `ApiLocaleString`, `ApiTestRunner` (for tests),
  `initialize_default_roles_for_tenant` (used during tenant creation to seed default roles).

Both dependencies are workspace deps. Cross-package imports go through the public `swiss_ai_hub.api` /
`swiss_ai_hub.core` interfaces (NOT deep paths) — same convention as every other cross-package import in this repo.

**Apache-2.0 → AGPL is one-way compatible**: Apache code can be embedded in this AGPL package, but the resulting
artifact is AGPL. AGPL code may NOT be embedded back into the Apache-2.0 packages. Do not let `sysadmin_api` symbols
leak into `core` or `api`.

## Commands

| Command         | What it does                                                     |
| --------------- | ---------------------------------------------------------------- |
| `make run-dev`  | uvicorn with hot reload on **:8001** (avoiding main api on 8000) |
| `make run-prod` | gunicorn multi-worker on :8000 (production / Docker)             |
| `make test`     | uv run pytest                                                    |
| `make pr-ready` | format + lint                                                    |

## Essential files

- Production entry: `swiss_ai_hub/sysadmin_api/main.py` (`swiss_ai_hub.sysadmin_api.main:app`)
- Standalone runner: `swiss_ai_hub/sysadmin_api/sysadmin_runner.py`
- Controller(s): `swiss_ai_hub/sysadmin_api/routes/tenant_admin/`
- Tests: `tests/tenant_admin/`
- License terms: `LICENSE` (AGPL-3.0-or-later)
- Repo-wide license matrix: `LICENSES.md` (root)
