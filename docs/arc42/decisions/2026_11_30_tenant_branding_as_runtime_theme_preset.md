# Tenant Branding as a Runtime Theme Preset

## Context

Enterprise customers and resellers want to present the hub as their own product (#1000, epic #2529). Today every user
sees the same logo and colours, the browser tab has no title, and there is no favicon at all. The issue leaves the
theming approach to refinement: PrimeVue design-token presets per tenant, flat CSS custom properties per tenant, or a
mix.

Three facts shape the answer:

- The web UI already themes through PrimeVue 4: `themes/aihub-theme.ts` defines the preset, and `tailwindcss-primeui`
  maps the Tailwind `primary-*` and `surface-*` classes to the same `--p-*` CSS variables the preset writes.
- Every save of `TenantMetadataEntity` re-syncs OpenWebUI access (`AccessChangeHook`), and the sysadmin tenant list
  loads every row.
- Anonymous endpoints must not reveal which tenants exist (ADR
  `2026_10_05_tenant_login_links_resolved_from_api_setting`). Tenant login links send visitors straight to their
  identity provider, so no page before login knows the visitor's tenant anyway.

Emails and PDF exports were taken out of the issue's scope on 2026-11-23. Invitation and password mails come from
Keycloak, one realm for every tenant.

## Decision Drivers

- *An unbranded tenant looks exactly as today*, and no tenant has to configure anything.
- *One mechanism* for PrimeVue components and Tailwind classes.
- *Reveal nothing about tenants* to visitors who are not signed in.
- *No script from a tenant*: branding is data, never code or markup the browser executes.
- *Nothing new to provision*: no bucket, no CDN, no CSP origin.

## Decision

- **Branding is a runtime PrimeVue preset.** The UI turns a tenant's primary colour into a palette (`palette()` from
  `@primeuix/themes`) and applies `usePreset(AIHubPreset, overrides)`, always on top of the unchanged platform preset,
  so a colour that was removed does not linger; without colours it restores the default preset. Through
  `tailwindcss-primeui` the same variables recolour Tailwind classes, so there is no second set of CSS properties. The
  accent colour drives the highlight tokens (selected items in lists and menus) and the login page panel. The font is a
  name only, put in front of the platform font list: a font CDN is blocked by the CSP (`font-src 'self' data:`) and
  would send every page view to a third party.
- **Branding has its own collections.** `TenantBrandingEntity` (`tenant_branding`, one row per tenant, empty fields mean
  the default) and `BrandingImageEntity` (`branding_images`). Neither touches `TenantMetadataEntity`, so a logo upload
  never re-syncs OpenWebUI. Deleting a tenant's metadata cascades to both.
- **Images live in FerretDB and are served by the API.** A logo is at most 512 KB, a favicon 128 KB, and only PNG, JPEG,
  WebP or ICO, recognised by their first bytes. SVG is refused: served from the app's own origin, an SVG opened directly
  runs its scripts. `GET /api/v1/branding/images/{image_id}` is anonymous, same-origin (no CSP change), and marked
  immutable, because every upload gets a new **random** id. A content hash would have deduplicated uploads but let
  anyone holding a customer's public logo ask whether that customer is a tenant.
- **Visitors who are not signed in see only the instance's branding.** `GET /api/v1/branding/default` returns the
  startup tenant's branding, which is the instance's own (#1110 seeds it from the environment). A tenant's branding is
  read at `GET /api/v1/branding/tenants/{tenant_id}`, where the auth handler checks membership as on every route
  carrying `{tenant_id}`. The controller is not a `TenantScopedController`, because every one of those is listed as an
  app in the navigation.
- **Sysadmins write it.** `TenantBrandingAdminController` in `packages/sysadmin-api` serves
  `GET`/`PATCH /admin/tenants/{tenant_id}/branding` and
  `PUT`/`DELETE /admin/tenants/{tenant_id}/branding/{logo|favicon}`. Their page is the tenant's Branding tab in
  sysadmin-web (#1003). It holds every change as a draft, chosen images included, until Save, and previews the draft in
  a mock of the interface whose colours come from the same preset overrides. The sysadmin UI itself stays unbranded: it
  is the platform's plane, not a tenant's, so the preview sets the theme's variables on the mock alone.
- **A tab remembers the brandings it has shown.** The UI keeps each branding it fetched in session storage and shows it
  while the fresh copy loads. Without that, every reload and tenant switch would flash the platform look for the length
  of one request. Session storage ends with the tab, so a shared browser keeps no lasting record of which tenants
  someone saw.
- **Keycloak's sign-in page links the instance's branding from the hub.** Keycloak cannot read the branding, and a
  theme's `theme.properties` names only stylesheets inside the theme. The `aihub` login theme therefore overrides
  Keycloak's `theme-resources.ftl` so that, after its own stylesheets, every page links
  `<aihubUrl>/api/v1/branding/default/keycloak.css`. That anonymous route turns the instance's branding into a few
  rules: the logo, the primary colour on the Sign in button in the shades the UI's dark mode uses (the page is always
  dark, and a dark brand colour would vanish on its card), and the accent colour as a stripe on the form. An unbranded
  instance gets an empty stylesheet, so the page looks as before. A cross-origin stylesheet needs neither CORS nor a
  change to Keycloak's CSP, which restricts no styles or images, and Keycloak's `Referrer-Policy: no-referrer` keeps the
  login URL out of the request. The link loads with `media="print"` and an inline `onload` switches it to `all` once the
  stylesheet arrives, so the page never waits for the hub: Traefik sets no response timeout, and a hub that hangs would
  otherwise leave the sign-in page of every app blank. Keycloak's CSP sets no `script-src`, so the handler runs. The
  browser tab says only "Sign in" (`loginTitle` in the theme's messages): the title comes from the realm's display name,
  which the hub does not write. Production Keycloak reads theme messages only at start, so the compose service carries a
  digest of the theme as a label and `docker compose up` recreates Keycloak when a release changes it (#2718).

**Alternatives considered:**

- **Flat CSS custom properties per tenant.** Would duplicate what the preset already writes and leave PrimeVue
  components on the old colours unless every token were mapped by hand.
- **Branding fields on `TenantMetadataEntity`.** Simplest schema, but every save re-syncs OpenWebUI access and the
  tenant list would carry the images.
- **Images in a SeaweedFS bucket.** Matches "SeaweedFS for uploads", but needs a bucket provisioned by two services,
  leaves orphans when an upload replaces another, and its presigned URLs expire, which a favicon link cannot survive.
  Images this small fit a document easily, and the FerretDB backup already covers them.
- **A public branding endpoint per tenant.** Would brand the login page behind a tenant link, but answers "does tenant X
  exist" to anyone, which ADR `2026_10_05_tenant_login_links_resolved_from_api_setting` rules out.
- **Writing the branding into the Keycloak realm.** The realm's display name would carry the title too, but the API's
  service account would need `manage-realm`, which also lets it change login flows and other realm settings.
- **A script in the Keycloak theme fetching the branding as JSON.** Needs the Keycloak origin in the API's CORS list and
  code in the theme to put each value in place, where a stylesheet needs neither.
- **A render-blocking link with a response timeout in Traefik.** A timeout short enough for a sign-in page would also
  cut off the API requests that answer only when their work is done, and the page would still stay blank until it
  struck.
- **Copying Keycloak's whole `template.ftl` into the theme.** Would place the link just as well, but a copy of the page
  template drifts from Keycloak's with every upgrade; `theme-resources.ftl` is three short macros.

## Consequences

- The preview is a mock, so a change to the interface's layout does not reach it by itself; only its colours, font,
  title and images follow the real mechanism.
- Switching tenant re-themes the open page without a reload. Another browser tab picks up a change at its next refetch.
- The OpenWebUI chat keeps its own name and logo: its licence restricts rebranding, and it is configured per instance,
  not per tenant. Keycloak's mails and the rest of its look stay per realm; its sign-in page shows only the instance's
  branding.
- Keycloak's sign-in page never waits for the hub. When the stylesheet arrives after the page has rendered, as from a
  slow hub, a branded instance shows the default look until it does; a hub that hangs or refuses the connection leaves
  the default look. Its 60-second cache lets a sysadmin's change through within a minute.
- Right after a sysadmin changes a branding, a tab that already showed the old one shows it for a moment before the
  fresh copy replaces it. The first page of a new tab shows the platform look until its branding arrives.
- `theme-resources.ftl` must be compared with Keycloak's copy on each Keycloak upgrade.
- Only Docker Compose deployments mount the `aihub` theme. The Kubernetes chart ships none, so Keycloak falls back to
  its own look there, and the sign-in page stays unbranded until the chart ships the theme.
- A font that is not installed on a user's device silently falls back to the platform fonts. Shipping font files would
  need an upload of its own.
- Binary data now lives in FerretDB for the first time; anything larger than these images still belongs in SeaweedFS.
