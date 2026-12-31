# packages/web - Admin & Management UI

**Purpose**: Nuxt 3 frontend for Swiss AI Hub. Admin interface for agents, processes, threads, knowledge, models, roles,
dashboards, and chat. Vue 3 Composition API, TypeScript strict, PrimeVue, Tailwind CSS, Pinia-Colada. Client-side only
(no SSR).

## Folder Structure

```
packages/web/
├── .app/                    # Nuxt layer entry point (extends parent, runtimeConfig, FormKit config)
├── assets/css/              # Global CSS (main.css)
├── components/              # Domain-organized Vue components (~170 files)
│   ├── Agent/               # Agent cards, configuration, workflow visualization
│   ├── Chat/                # Chat interface
│   ├── Dashboard/           # GridStack dashboard widgets (ApexCharts)
│   ├── Event/Display/       # 26 event display components (agent timeline)
│   ├── Event/List/          # Event timeline container (PrimeVue Timeline)
│   ├── FormKit/             # Custom FormKit inputs (AgentSelector, ModelSelect, etc.)
│   ├── Navigation/          # Left nav, breadcrumbs
│   ├── Process/             # Process management + walkthrough UI
│   ├── Structural/          # Layout primitives (Screen, Column, Substructure)
│   ├── Thread/              # Thread display
│   ├── Workflow/            # VueFlow agent workflow visualization
│   └── ...                  # Costs, Display, Evaluation, Knowledge, Memory, Models, etc.
├── composables/             # Pinia-Colada query/mutation wrappers (domain-organized)
│   ├── agent/               # useAgentInstances, useAgentClasses, mutations
│   ├── thread/              # useThreads, useThreadEvents (WebSocket real-time)
│   ├── tenant/              # useTenant — reads tenant id from either route shape (`[tenant]` or `[tenant_id]`)
│   ├── branding/            # useTenantBranding, useDefaultBranding, useResolvedBranding, useApplyBranding (see Branding)
│   ├── tenant-admin/        # useTenantAdminList, useConfigureTenant, useUpdateTenant, useDeleteTenant, useUnconfiguredTenantIds
│   ├── form/                # useFormKitTransform (backend schema → FormKit nodes)
│   ├── userFiles/           # useUserFiles, useUserFileContent, useUploadUserFiles, useCreateUserFolder, useMoveUserFile, useDeleteUserFile (My Files; components in `components/UserFiles/`)
│   ├── event/               # useEventComponent (event → display component resolver)
│   └── ...                  # auth, chat, dashboard, document, evaluation, file, etc.
├── i18n/locales/            # de.yaml, en.yaml, fr.yaml, it.yaml
├── layouts/                 # default.vue, anonymous.vue, sysadmin.vue (sysadmin-only routes)
├── middleware/              # auth.global.ts (OIDC guard on all routes); suite-app.ts, agent-instance.ts (page guards that refuse onto error.vue)
├── pages/                   # File-based routing
│   ├── [tenant]/service/    # Tenant-scoped admin pages (regular users + tenant admins)
│   └── sysadmin/            # Sysadmin tenant management (requires AIHubSysAdmin realm role)
├── plugins/                 # 0.runtime-config.client.ts (config), api-client.client.ts (SDK), oidc-client.ts, apexcharts.client.ts, can-directive.client.ts (v-can)
├── sdk/client/              # Auto-generated HeyAPI TypeScript client (NEVER edit)
├── tests/                   # node:test suites (`make test`) for plain TS modules and the v-can plugin, with Nuxt globals stubbed; not shipped
├── themes/                  # aihub-theme.ts (PrimeVue Aura preset customization)
├── types/                   # Shared TypeScript types (NavItem, DashboardWidget, etc.)
└── utils/                   # Plain helpers with no Vue/Nuxt context (apiResponseGuard — SDK onResponse hook; ssoSessionCheck — once-per-session SSO probe flag; httpError — status and fatal error for a middleware's refusal; markdownSanitizeSchema — MDC allowlist; accessRuleMatcher + accessCapabilityDraft — in-browser preview of capability edits; accessLevelBatcher — collects the access checks of one render into one request)
```

## Auth and locale

`composables/auth/useAuth.ts` passes `redirect_uri` / `post_logout_redirect_uri` per `login()` / `logout()` call from
the live locale; the `UserManager` built once in `plugins/oidc-client.ts` keeps bootstrap-locale defaults only for
silent renew. Do not read the locale in the plugin for anything user-visible. The preferred locale is persisted
server-side (`PUT` on my-account locale, restored by `useRestorePreferredLocale`), so it survives logout and a second
device. `logout()` is a top-level `signoutRedirect()`, not a cross-origin `fetch`.

A page embedding an iframe that signs in through Keycloak's SSO cookie (the OpenWebUI chat) declares
`definePageMeta({ embedsSsoIframe: true })`. `middleware/auth.global.ts` then renews the session on entering it and
sends the user to a top-level login if Keycloak has ended the session, so the frame never shows Keycloak's login form.
On such a page these checks run in the background so the iframe loads meanwhile, and the chat page covers the
iframe with `ChatStartupOverlay` until Open WebUI reports that the chat started (`useChatStartup`, the `aihub:chat`
protocol in `infra/deployment/docker/open-webui/mods/README.md`). See the 2026-10-30 and 2026-12-18 addenda of ADR
`2026_02_19_parent_app_owns_auth_state_for_iframe_services`.

## Nuxt Layer Architecture

The `.app/` directory is the actual entry point — it extends the parent via `extends: ['..']` in its `nuxt.config.ts`.
`pnpm dev` runs `nuxi dev .app`. The parent `packages/web/` provides components, composables, pages, and config. `.app/`
adds `runtimeConfig` (OIDC, WebSocket endpoint, env vars). FormKit registration lives in the layer itself
(`packages/web/formkit.config.ts`, wired via `formkit.configFile` in `nuxt.config.ts`), so extenders inherit it.

**New top-level directory → add it to `files` in `package.json`.** `@swiss-ai-hub/web` is published to npm with a
`files` allowlist; a directory missing from it is absent from the tarball, and any shipped file importing from it breaks
every npm extender. In-repo extenders (`sysadmin-web`) resolve the workspace symlink and never notice. Check with
`npm pack --dry-run` in `packages/web`.

## Page Composition Pattern

Master-detail layout using nested Nuxt routing:

```
StructuralScreen                          ← list page (agents.vue)
  StructuralColumn title="Agents"         ← list panel
    AgentCard × N
  NuxtPage                                ← renders detail hub page
    SelectButton (sub-nav)                ← NavItem tabs
    NuxtPage                              ← renders leaf page (overview, config, etc.)
      StructuralColumn title="Overview"   ← detail panel (close-route="/service/agents")
```

**StructuralColumn** props: `title`, `loading` (shows ProgressBar, suppresses slot content), `closeRoute` (back button),
`size` (`'small' | 'normal' | 'large'`), `childColumn` (h2 → h3 heading).

**StructuralScreen**: Full-height scrollable container. `2xl:flex-row` creates side-by-side columns on large screens.

**Key rule**: List pages contain `<NuxtPage />` — they ARE the layout frame for their detail children. Don't create
separate layout files for detail pages.

## NavItem Pattern

```typescript
type NavItem = { name: string; key: string; path: string; isActive: () => boolean }
```

`isActive` is a **function returning boolean**, not a boolean. Always define as a closure:

```typescript
const isActive = (path: string) => () => route.path.startsWith(localePath(subPath(path)))
```

Sub-page navigation uses PrimeVue `<SelectButton>` with NavItem options.

## Pinia-Colada (State Management)

**Query pattern** (GET):

```typescript
export const useAgentInstances = defineQuery(() => {
  const { data: agentInstances, isPending: agentInstancesAreLoading } = useQuery<FullAgentInstanceDto[]>({
    key: () => ['agent-instances'],                                          // MUST be a function
    staleTime: minutesToMilliseconds(5),                                     // date-fns helper
    query: async () => await getAllAgentInstances({ composable: '$fetch' }), // composable: '$fetch' REQUIRED
  })
  return { agentInstances, agentInstancesAreLoading }
})
```

**Mutation pattern** (POST/PUT/DELETE):

```typescript
export const useDeleteAgentInstance = defineMutation(() => {
  const queryCache = useQueryCache()
  const { mutateAsync: deleteAgentInstanceMutation } = useMutation({
    mutation: async ({ agentClass, agentId }: { agentClass: string, agentId: string }) => {
      await deleteAgentInstance({ composable: '$fetch', path: { agent_class: agentClass, agent_id: agentId } })
      queryCache.invalidateQueries({ key: ['agent-instances'] })                       // Broad
      queryCache.invalidateQueries({ key: ['agent-class-instances', agentClass] })     // Specific
    },
  })
  return { deleteAgentInstance: deleteAgentInstanceMutation }
})
```

**Conventions**:

- `defineQuery`/`defineMutation` are auto-imported — no explicit import needed
- Query keys: always `() => [...]` (function returning array, not plain array)
- `staleTime: minutesToMilliseconds(5)` — standard cache duration, use `date-fns` helper
- Route-dependent queries: `enabled: useRouteReady('param_name')` prevents firing before route resolves
- Export as `export const useFoo = defineQuery(...)` (named export, not default)
- Mutations invalidate both broad and specific query keys
- **`composable: '$fetch'` REQUIRED** on every SDK call (HeyAPI Nuxt adapter requirement)

## SDK Generation

- **Generate**: `pnpm generate-sdk` (requires API running at localhost:8000)
- **Config**: `openapi-ts.config.ts`
- **Output**: `sdk/client/` — NEVER edit, fully generated
- **Import types**: `import type { AgentDto } from '@core/sdk/client'`
- **Import endpoints**: `import { getAgent } from '@core/sdk/client'`
- **`@core` alias** = app root (`packages/web/`), defined in `nuxt.config.ts`

SDK client initialized in `plugins/api-client.client.ts` with global auth token injection and error handling. This
plugin runs in every app that extends this layer (including `sysadmin-web`), which is why it lives in a plugin rather
than `app.vue` — extenders supply their own `app.vue`, so anything in the layer's `app.vue` would not run for them.

The plugin also installs `createHtmlResponseGuard` (`utils/apiResponseGuard.ts`) as `onResponse`. It rejects `2xx`
`text/html` responses — the SPA shell nginx serves when Traefik drops the `api` router — so they never land in the
Pinia-Colada cache as DTOs. Two rules follow:

- **Never set `onResponse` on this client in an extender's `setConfig`.** `mergeConfigs` is a shallow spread, so it
  replaces the guard instead of adding to it.
- **Any other SDK client must install the guard itself** (as `sysadmin-web` does for its sysadmin-api client).

**Dates in request bodies go out as `{}`.** The client's `unwrapRefs` rebuilds a body key by key, and a `Date` has no
enumerable keys, so the API answers 422 even though the generated request type asks for `Date`. Send `toISOString()` and
cast the body, as `composables/token/useCreateToken.ts` does. Response dates are unaffected: the generated transformers
parse them.

## FormKit Dynamic Forms

The backend defines form schemas (`FormkitElement[]`), the frontend renders them dynamically.

**Flow**: Backend `AgentConfig.as_form()` → SDK `FormkitElement[]` → `useFormKitTransform().buildFormKitSchema()` →
`<FormKitSchema :schema="schema" />` → rendered form.

**Custom FormKit inputs** (registered in `formkit.config.ts`, which `nuxt.config.ts` points `formkit.configFile` at):
`agentSelector`, `chipsInput`, `columnSelect`, `documentTypeSelect`, `knowledgeDatabaseSelector`, `iconSelector`, `localeInput`, `modelBoundNumber`,
`modelGatedCheckbox`, `modelSelect`, `secretFileInput`, `tenantSelect`, `vectorStoreInput`. `modelBoundNumber` and
`modelGatedCheckbox` read the model picked elsewhere on the form through `useReferencedModel`, which follows the root
node's `commit` the way `KnowledgeCollectionSelector` does.

**Custom validation rules** are registered in the same file under `rules`, with their messages under `messages` (one
entry per locale). The backend attaches a rule to a field via `PrimeVueElement.additional_validation_rules`, which
surfaces as the FormKit node's `validation` string. Cross-field rules read siblings with `node.at('<field_name>')` —
FormKit tracks whatever the rule reads, so it re-runs when that sibling changes too. Such rules are advisory: the API
validates submissions against a JSON Schema and never sees them.

An element whose value is an **object** needs more than that. FormKit's built-in `required` only asks whether a value is
present, so it passes on a `localeInput` with every locale blank, or an `agentSelector` with a class chosen and no
instance. Such an element overrides the `validation` computed property on the Python side to emit its own rule instead
of `required` (`localeRequired`, `agentRefRequired`), and that rule must set `skipEmpty = false` or it never runs on a
never-touched field, whose value is still `null` — precisely the case it exists to catch. Add a message for all four
locales.

Custom input components receive props via `context` (not Vue props): read from `context.value`, write via
`context.node.input(newValue)`.

**Number inputs clamp to their maximum while typing.** PrimeVue's `InputNumber` applies `max` only on blur, so typed and
pasted digits used to show values no save accepts and, past 2^53, garbled numbers (aihub-core-private#76). A digit or
paste that would pass the maximum sets the field to the maximum, as PrimeVue does on blur: typing 20000 where 3600 is
the most shows 3,600. `formkit.config.ts` therefore replaces `primeInputNumber` with `BoundedInputNumber`, and
`ModelBoundNumber` and the role usage limit wrap their input the same way: `useNumberInputCeiling` handlers on the
wrapper in the **capture** phase, so they run before PrimeVue's own. Any `InputNumber` placed by hand needs the same
wrapper, and a `setValue` that writes its model. Without a `max`, a field is held to the values whose digits, fraction
included, fit a double: the FormKit wrapper rounds to `maxFractionDigits` (6 by default from the backend) by
multiplying, which garbles anything above about 9 billion.

**Repeater elements** must be extracted separately and rendered via `<FormKitRepeater>` — the standard `repeater` type
is not supported inside `<FormKitSchema>`. A repeater inside a nullable group is therefore drawn outside it, so
`RepeaterConfig.enabledBy` lists the "Enable X" toggles of the groups around it and `isRepeaterEnabled` hides it (and
its wizard step) while any of them is off.

## Access-Aware UI

`v-can` (`plugins/can-directive.client.ts`), `<CanAccess>` and `useCanAccess` (`composables/access/`) ask
`POST /{tenant_id}/my-account/access-levels` for the user's level on a permission template and hide or disable what the
answer rules out. The README's "Show only what the user may do" is the usage doc. Never decide access in the browser
from rules: `accessRuleMatcher` previews a role editor's draft and knows nothing of the tenant ceiling, the sysadmin
bypass or a token's scope.

- Each template is its own query (`['tenant', id, 'access-level', template]`, 5 min). `AccessLevelBatcher` sends the
  templates asked for within one task as one request, so a check per component is cheap. Tenant switches and role
  mutations already invalidate the whole cache.
- Gate background calls (pollers, intervals) on `useCanAccess` and call its `recheckAccess()` on a 403: Pinia Colada's
  `refetch()` ignores `enabled`, so an interval must check the flag itself (`useNotificationPoller` is the example).
- Use the template the backend route guards with, placeholders filled. A malformed one fails only its own check.
- `v-can` hides like `v-show`, so what it hides still mounts and fetches. Use `<CanAccess>` (v-if semantics, `#fallback`
  slot) when hidden content would call an API the user cannot reach.
- Checks are false until answered: pass `undefined` as the template while its parts are unknown.

## Real-Time Events (WebSocket)

Uses **VueUse `useWebSocket`** — NOT Socket.IO:

- Single WebSocket in `composables/thread/useThreadEvents.ts`
- Auth via first message: `ws.send(JSON.stringify({ type: 'auth', token }))`
- New events pushed directly into Pinia-Colada cache via `queryCache.setQueryData()` (no refetch)
- Terminal events (`StopEvent`, `ExceptionEvent`) trigger `queryCache.invalidateQueries()`
- Auto-reconnect: `{ retries: -1, delay: 1000 }`

## Markdown Rendering

`MarkdownRenderer` (`<MDC>`) renders chat messages, LLM output, ingested documents and user files. `nuxt.config.ts`
registers `rehype-sanitize` with `utils/markdownSanitizeSchema.ts`, a strict allowlist: prose tags, tables, code, our
`markdown-figure`/`markdown-table` MDC components, and only `http(s)`/`mailto`/relative links (`s3` for images, which
`ResolveImageComponent` presigns). A new MDC component or HTML tag renders only once it is added there. The schema is
serialised into MDC's generated config, so it must stay plain JSON.

## Content-Security-Policy

The production images serve `nginx.conf.template`; `docker/start.sh` builds the whole policy into
`CONTENT_SECURITY_POLICY` from the Keycloak, OpenWebUI and WebSocket origins in the container env and the inline-script
hashes from `docker/csp-script-hashes.mjs` (computed at build). A `location` with its own `add_header` drops every
server-level header, so each such block repeats the CSP and HSTS lines (`location /` serves every HTML route).
`script-src` has no `'unsafe-inline'`/`'unsafe-eval'`: never add code that evaluates strings or injects inline scripts.
Icons fall back to the Iconify API, so its hosts are in `connect-src`. `img-src` and `connect-src` name the S3 origin
from `S3_STORAGE_PUBLIC_ENDPOINT` (presigned figure URLs, knowledge uploads), so markdown cannot load images from other
hosts to leak data; without that variable they fall back to `https:`. A UI feature that shows external images needs a
new origin in `start.sh`.

## Event Display System

26 components in `components/Event/Display/` — one per event type (ChunkEvent, LLMEvent, RetrieverEvent, etc.).

- `EventDisplayBase.vue`: wrapper card (icon, timestamp, raw-data toggle). All event components wrap in this.
- `composables/event/useEventComponent.ts`: `resolveComponentForEvent(event)` maps `_event_name` → Vue component. Falls
  back through `_parent_event_names` for inheritance-based matching. Unknown events → `EventDisplayUnknownEvent`.
- **Event timestamps are in nanoseconds** — divide by `1_000_000` for JavaScript milliseconds.

## i18n

- 4 languages: `de`, `en`, `fr`, `it` (lazy loaded YAML files in `i18n/locales/`)
- Strategy: `prefix` — URLs include locale: `/en/service/agents`, `/de/service/agents`
- Default locale: `en`
- **ALL navigation MUST use `localePath()`**: `router.push(localePath('/service/agents'))` — never bare paths
- Import `useLocalePath` from `'#i18n'` (auto-imported in most contexts)
- All 4 locale files must have matching keys

## PrimeVue Component Exclusions

These PrimeVue components are **excluded from Nuxt auto-import** (registered globally via FormKit bridge instead):

- All form inputs (`wrappedPrimeInputs` in `nuxt.config.ts`): `InputText`, `Select`, `Checkbox`, `DatePicker`, etc.
- `Button`, `Form`, `FormField`, `Chart`

They still work in templates — they're globally registered through `@sfxcode/formkit-primevue` and PrimeVue's own
registration. Don't add manual imports for them.

## Auto-Imports

**Auto-imported** (no explicit import needed):

- All composables from `composables/` and `composables/**/`
- Top-level exports of `utils/` (Nuxt default; nested folders are not scanned). `composables/` is for `use*` functions
  that need Vue/Nuxt context; plain helpers that run outside a component (ofetch hooks, formatters) go in `utils/`
- `defineQuery`, `defineMutation`, `useQuery`, `useMutation`, `useQueryCache` (Pinia-Colada)
- `computed`, `ref`, `watch`, `onMounted` (Vue)
- `useRoute`, `useRouter`, `navigateTo` (Nuxt)
- `useI18n` (i18n)
- PrimeVue components (except excluded ones above)

**Needs explicit import**:

- SDK types/endpoints: `import { ... } from '@core/sdk/client'`
- `useLocalePath` from `'#i18n'`
- VueFlow: `import { VueFlow } from '@vue-flow/core'` + CSS imports
- GridStack: `import { GridStack } from 'gridstack'` + CSS import

## Dark Mode

Class-based: `.dark` on `<html>`. Both Tailwind (`darkMode: ['class']`) and PrimeVue theme (`darkModeSelector: '.dark'`)
use this. Use `dark:` Tailwind prefix for dark-mode styles.

## Branding

A tenant's colours, font, title, logo and favicon are applied at runtime by `useApplyBranding` (ADR
`2026_11_30_tenant_branding_as_runtime_theme_preset`). `layouts/default.vue` applies the route tenant's branding, or the
instance's own (`useDefaultBranding`) where no tenant is in the route. The anonymous layout applies none, so its screens
apply the instance's own themselves (`Auth/LoginPanel.vue`, `pages/select-tenant.vue`, `pages/auth/callback.vue`), since
no tenant is known there. `error.vue` replaces the whole app. An address that matches no page has no tenant in its
route, so it reads the tenant from the address itself and shows that tenant's branding (`useTenantBranding` with the
tenant passed in, fetched only once membership is confirmed), else the branding last applied (`useLastAppliedBranding`).
Rules that follow:

- **Colours go through the preset.** `utils/brandingPreset.ts` turns them into a `usePreset(AIHubPreset, overrides)`
  call, and `tailwindcss-primeui` carries the primary palette to Tailwind's `primary-*` classes. Use `primary`/`surface`
  tokens or classes for anything that should follow the brand; a hard-coded colour will not.
- **Text buttons follow the brand.** A `variant="text"` button with the default severity takes the primary colour for
  its icon, hover and press, and that colour is near-black only while a tenant is unbranded. Where it must stay neutral,
  add `NEUTRAL_TEXT_BUTTON_CLASSES` (`utils/neutralTextButton.ts`), as every button of the navigation rail and top bar
  does except the active app.
- **The theme is global.** `useApplyBranding` restores `AIHubPreset` when its component goes away, so call it once per
  screen: from the default layout, from `error.vue`, or from a screen of the anonymous layout. Never call it from a page
  inside the default layout, where it would sit next to the layout's own call.
- **Fonts** come from the `--aihub-font-family` variable in `assets/css/main.css`; do not set `font-family` elsewhere.
- **Logo and favicon** come from `useResolvedBranding`, which falls back to `assets/images/logo.png` and `favicon.png`.
- **No flash between brands.** `useTenantBranding` and `useDefaultBranding` keep each branding they fetch in session
  storage (`utils/brandingCache.ts`) and return it as `placeholderData` while the fresh copy loads. Key the entry by the
  tenant the request asked for, not by the route when the answer arrives: a tenant switch can land in between.
  `useTenantBranding` is a plain composable, not a `defineQuery`, so its key follows the layout's own route: while the
  layout replaces the error page, that route is already the next page's, and the one on screen has no tenant yet.

## Sysadmin Layout

Tenant administration lives in the `packages/sysadmin-web` layer (its own `sysadmin.vue` layout + pages), used
exclusively by users with the `AIHubSysAdmin` Keycloak realm role. Because that app IS the sysadmin app, its routes are
mounted at `/tenants/...` — there is NO `/sysadmin/` URL prefix. The route shape is independent of the regular
`/[tenant]/service/...` admin pages:

- `/tenants` — tenant list (Active + Orphaned + Unconfigured states)
- `/tenants/[tenant_id]/overview` — metadata edit
- `/tenants/[tenant_id]/roles` — role management within the tenant
- `/tenants/[tenant_id]/users` — user list within the tenant (read-only; user lifecycle managed in Keycloak)

`useTenant()` reads from either `route.params.tenant` (regular routes) or `route.params.tenant_id` (sysadmin routes), so
role/user composables work transparently in both contexts.

## Agent Class vs Agent Instance

The UI strictly separates blueprint from profile:

- **AgentClass** = blueprint/definition (what an agent can do)
- **AgentInstance** = deployed profile (configured instance of a class)
- Route params: `agent_class` and `agent_id` are always separate
- Different composables: `useAgentClasses()` vs `useAgentInstances()`

## Commands

| Command             | What it does                                             |
| ------------------- | -------------------------------------------------------- |
| `pnpm dev`          | Dev server at localhost:3333 (via Nuxt layer in `.app/`) |
| `pnpm lint`         | ESLint + auto-fix (SonarJS, Tailwind, import order)      |
| `pnpm generate-sdk` | Regenerate TypeScript SDK from API OpenAPI spec          |
| `pnpm build`        | Production build (static generation)                     |

`make test` runs `node --test tests/*.test.mjs`: plain TS modules transpiled with `typescript.transpileModule`, as in
sysadmin-web. There is no Vitest.

## Development Workflow (New Feature)

1. Add API endpoint in `packages/api`, run `pnpm generate-sdk`
2. Create composables in `composables/<domain>/use*.ts` (defineQuery/defineMutation)
3. Create list page: `pages/service/<domain>.vue` with StructuralScreen + StructuralColumn + NuxtPage
4. Create detail hub: `pages/service/<domain>/[param].vue` with SelectButton nav + NuxtPage
5. Create leaf pages: `pages/service/<domain>/[param]/overview.vue` etc. with StructuralColumn
6. Create components: `components/<Domain>/Card.vue`, etc.
7. Add i18n keys to all 4 locale files (`de.yaml`, `en.yaml`, `fr.yaml`, `it.yaml`)

## Essential Files

- Nuxt config: `nuxt.config.ts`
- Nuxt layer entry: `.app/nuxt.config.ts`
- FormKit config (inputs, validation rules, messages): `formkit.config.ts`
- ESLint config: `eslint.config.js`
- Tailwind config: `tailwind.config.mjs`
- PrimeVue theme: `themes/aihub-theme.ts`
- SDK config: `openapi-ts.config.ts`
- SDK output: `sdk/client/` (generated, never edit)
- Auth plugin: `plugins/oidc-client.ts`
- Auth middleware: `middleware/auth.global.ts`
- Layout primitives: `components/Structural/Screen.vue`, `Column.vue`, `Substructure.vue`
- FormKit transform: `composables/form/useFormKitTransform.ts`
- Event resolver: `composables/event/useEventComponent.ts`
- WebSocket events: `composables/thread/useThreadEvents.ts`
- NavItem type: `types/NavItem.ts`
- App entry: `app.vue` (global setup — theme imports, toast/confirm providers)
- SDK client plugin: `plugins/api-client.client.ts` (SDK base URL + auth — runs in this app and all extenders)
- Runtime config plugin: `plugins/0.runtime-config.client.ts` (maps `window.__AIHUB_CONFIG__` into
  `runtimeConfig.public`; runs first due to numeric prefix)
