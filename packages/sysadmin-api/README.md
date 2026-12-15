# packages/sysadmin-api — Swiss AI Hub system administration API

**License**: AGPL-3.0-or-later. Network-copyleft: hosted modifications must publish their source. See `LICENSE` for full
terms.

System administration plane for Swiss AI Hub. Carries endpoints that operate **above** the per-tenant data plane:
managing tenants, sysadmin role-gated platform actions, and (in future) other AIHubSysAdmin-only operations. Runs as its
own FastAPI service on `sysadmin.${DOMAIN}/api/v1/*`.

## Why a separate package?

The main `packages/api` ships under Apache-2.0. The sysadmin plane ships under AGPL-3.0-or-later (network-copyleft), so
it must be a separately-licensed artifact. Keeping it physically separate also avoids accidentally pulling AGPL terms
onto any Apache-2.0 dependency.

## What's in it

Owned by this package: `TenantAdminController` under `/admin/tenants/*` and `OpenWebuiModController` under
`/admin/openwebui-mods/*`, both gated by the SysAdmin role. Mod routes manage source/publication archives, host
compatibility, versioned tenant configuration, bundled initialization and global backend activation/restarts.
Publishing delegates compilation to the authenticated Open WebUI host; service credentials stay on the backend.
Global desired/committed snapshots use one MongoDB record with compare-and-swap updates. After committing changes,
SysAdmin publishes a Redis notification so subscribed Open WebUI workers fetch the committed snapshot. Desired-only
saves do not notify. Successful restart retries notify again without advancing the startup epoch. Notifications carry
no settings; notification failure does not undo the commit. Workers fetch committed state every sixty seconds to
recover missed changes.

The private `/internal/openwebui-mods/*` controller delivers committed state/immutable archives and accepts Redis worker
heartbeats using the platform SCIM credential. Public ingress excludes it. This service remains independent of
Open WebUI readiness, so a sysadmin can disable failing global selections when every host is down.
See the [mod contract](https://docs.ai-hub.bbv.ch/docs/3_sdk/6_feature_overview/1_openwebui_mods/).

Access capabilities, presets, default tenant rules and the tenant access matrix are evaluated by the main API through
`PlatformAccessProxy`, preserving the caller's authorization. These features require the main API to be reachable.

Re-mounted from `packages/api` (Apache-2.0) so sysadmin-web's inherited composables resolve same-origin against
sysadmin-api: `MyAccountController.get_my_identity()`, `MyTenantController.get_my_tenants()`, `UserController` (get/list
\+ role assign/revoke), `RoleController`, `AuthProviderController`. Code ownership stays in `packages/api`; sysadmin-api
only picks the surface it needs. See `packages/sysadmin-api/CLAUDE.md` for the full mount table.

In future: anything that requires the `AIHubSysAdmin` Keycloak realm role and is not tenant-scoped (platform-wide
sysadmin operations beyond tenant lifecycle).

## Runtime

- Port: `8000` inside the container, exposed as `sysadmin.${DOMAIN}/api/v1` via Traefik path-prefix routing on the
  sysadmin subdomain.
- Auth: Same Keycloak realm + same `aihub-frontend` client as the main `api`. Public administration uses the
  `AIHubSysAdmin` realm role. The private mod delivery controller uses the service credential described above.
- Runtime infra: MongoDB + NATS + Redis + S3 + `AccessChangeHook` (medium lifespan). `SysadminApiRunner` in
  `swiss_ai_hub/sysadmin_api/sysadmin_runner.py` wires the subset of dependencies needed by the controllers it mounts —
  deliberately omits Milvus / WebSocket / discovery / provisioners / RPC responders. S3 uses the existing
  deployment credentials; the private `openwebui-mods` bucket is created on first upload. See ADR
  `2026_05_26_sysadmin_api_full_self_contained_lifespan.md`.
- Local dev: `make run-dev` runs the API on port `8001` (so the main `api` on `8000` is unaffected).

## Tests

```
make test          # uv run pytest
make test-cov      # with coverage report
```

The `tests/conftest.py` mirrors `packages/api/playground/testing/tests/conftest.py` — same db-isolation, same auth and
entity mocks, same skip-external-provisioning behaviour. The shared fixtures all live in `swiss_ai_hub.core.testing.*`
and are imported here, not duplicated.

## Adding a new sysadmin endpoint

1. Create the controller and service under `swiss_ai_hub/sysadmin_api/routes/<domain>/` (one file per class). Use
   `Security(self.sys_admin_user())` from the `Controller` base class — every endpoint in this package must be
   sysadmin-gated unless it belongs to the explicitly private service-delivery controller.
2. Add an i18n entry for `name`/`description` under `swiss_ai_hub/sysadmin_api/i18n/translations/sysadmin/controllers.*`
   using `SysadminApiLocaleString` (the sysadmin counterpart of `ApiLocaleString` — keeps AGPL strings out of the
   Apache-2.0 `packages/api`).
3. Register on `runner.mount(...)` in `swiss_ai_hub/sysadmin_api/main.py` using the fluent builder pattern.
4. Add unit + sysadmin-gate tests in `tests/<domain>/`.

## See also

- `docs/arc42/decisions/2026_05_19_split-sysadmin-into-proprietary-packages.md` (ADR for the extraction)
- `docs/arc42/decisions/2026_05_26_sysadmin_api_full_self_contained_lifespan.md` (ADR for the medium lifespan)
- `packages/api/CLAUDE.md` — the parent API package
- `LICENSES.md` (repo root) — the per-package license matrix
