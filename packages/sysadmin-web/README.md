# packages/sysadmin-web — Swiss AI Hub system administration UI

**License**: AGPL-3.0-or-later. Network-copyleft: hosted modifications must publish their source. See `LICENSE` for full
terms.

A Nuxt 3 SPA dedicated to system administration: today, the multi-tenant management UI moved out of `@swiss-ai-hub/web`.
Hosted at `sysadmin.${DOMAIN}/*` and proxies API calls through the same origin to the `swiss-ai-hub-sysadmin-api` at
`/api/v1/*`.

## Why a separate package

The sysadmin plane is a separate deploy artifact on its own subdomain, isolating the sysadmin-only management surface
from the main app as a hard security boundary. Both `packages/web` and this package ship under AGPL-3.0-or-later, so the
separation is architectural — not a licensing boundary.

## Nuxt Layer over @swiss-ai-hub/web

This app is a Nuxt 3 Layer that **extends `@swiss-ai-hub/web`**, declared as a pnpm workspace dependency:

```jsonc
// package.json
{
  "dependencies": { "@swiss-ai-hub/web": "workspace:*" }
}
```

```ts
// nuxt.config.ts
export default defineNuxtConfig({
  extends: ['@swiss-ai-hub/web'],
})
```

Nuxt resolves `@swiss-ai-hub/web` via pnpm's node_modules symlink. The Layer extension inherits components, composables,
plugins (including OIDC auth), layouts, theme, tailwind config, primevue config, and i18n setup — no duplication.

Only sysadmin-specific assets live here:

- `pages/tenants*` — tenant list + per-tenant overview / roles / users / Open WebUI settings / branding
- `pages/access-matrix.vue` — read-only matrix of every resource against up to `max_tenants` (7) active tenants, picked
  in the tenant filter and applied when its list closes (a tenant removed from the closed filter applies at once)
- `components/TenantAdmin/{Card,Configure,Edit}.vue` — sysadmin tenant cards/forms
- `components/TenantAdmin/Branding*.vue` — branding form, its colour and image fields, and the preview
- `utils/tenantBrandingDraft.ts` — the branding draft the form edits and how it maps to the API
- `components/AccessMatrix/{Table,ResourceLabel,RowCells,LevelMark,Legend}.vue` — the matrix as a collapsible tree in
  the style of a tenant's "What these rules grant" view, its label column, each row's tenant cells, level marks and
  legend
- `composables/tenant-admin/*`, `composables/access-matrix/*` — Pinia-Colada queries + mutations for sysadmin endpoints,
  and `useAccessMatrixTree` (tree, search, section filter, expansion, header aggregates)
- `layouts/sysadmin.vue` — the sysadmin shell (top bar with Tenants / Access matrix navigation and "Exit to main app").
  Opted-in per page via `definePageMeta({ layout: 'sysadmin' })` so we don't override the inherited web `default.vue`
  for the inherited routes
- `middleware/sysadmin.global.ts` — refuses non-sysadmins
- `i18n/locales/*.yaml` — tenant administration and Open WebUI settings translations

## Open WebUI modifications

Tenant Open WebUI settings and Global Open WebUI share the package catalog and upload dialog. Composables under
`openwebui-mods/` manage source uploads, publication and versioned saves through the same-origin SysAdmin API.
Components retain failed-save drafts and distinguish saved desired settings, committed configuration/startup
generation, and recent worker reports. Restart confirmation ends when the commit response arrives; recovery remains
visible separately. Expiring reports are observations rather than a deployment inventory: zero reports is unknown,
and the UI never infers whole-deployment readiness from the workers that happen to report. See the
[administrator guide](https://docs.ai-hub.bbv.ch/docs/2_platform/10_chat_ui/16_openwebui_mods/) for the workflow and
[author guide](https://docs.ai-hub.bbv.ch/docs/3_sdk/6_feature_overview/1_openwebui_mods/) for package requirements.

`make test` checks concurrent-edit protection, scope-loss recovery and restart status using compiled Vue components
with fixture API responses. Production builds and browser/identity acceptance remain separate checks.

## Runtime

- Container port: `80`. Traefik fronts it at `sysadmin.${DOMAIN}/*`.
- API calls: same-origin `/api/v1/*` → routed by Traefik to `sysadmin-api` (path prefix on `sysadmin.${DOMAIN}`).
- The sysadmin role gate uses the local SDK's same-origin `getMyIdentity` endpoint at
  `/api/v1/active/my-account/identity`. Users without the role see the local `sysadmin-required` page; failed identity
  checks redirect to local login. Authenticated sysadmins stay within the tenant, access-matrix and global Open WebUI
  sections.
- Auth: same Keycloak realm + same `aihub-frontend` client as `@swiss-ai-hub/web`. The Keycloak SSO cookie makes silent
  renew transparent across `${DOMAIN}` and `sysadmin.${DOMAIN}`.
- LLM usage: `LITELLM_ADMIN_URL` (the LiteLLM admin origin, `https://litellm.${DOMAIN}` in compose,
  `http://localhost:4000` by default in dev) shows links to LiteLLM's usage page in the header and on each tenant's
  overview. Unset, the links are hidden.
- Dev port: `pnpm dev` binds Nuxt to `localhost:3334` and proxies `/api/v1` to the sysadmin-api on `localhost:8001`.

## Commands

| Command             | What it does                                               |
| ------------------- | ---------------------------------------------------------- |
| `pnpm dev`          | Dev server at localhost:3334; expects sysadmin-api on 8001 |
| `pnpm build`        | Static generation (`.app/.output/public`)                  |
| `make test`         | Mod administration component behavior checks              |
| `pnpm generate-sdk` | Regenerate TypeScript SDK from sysadmin-api OpenAPI spec   |
| `pnpm lint`         | ESLint with `--fix`                                        |

## See also

- `packages/web/README.md` — the parent admin UI (AGPL-3.0-or-later)
- `packages/sysadmin-api/` — the AGPL-3.0-or-later backend this UI talks to
- `LICENSES.md` (repo root) — the per-package license matrix
