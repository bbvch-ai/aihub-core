# Open WebUI mod host

This directory supplies the compiler, Svelte component adapter and native Python runtime used by AI Hub's derived
Open WebUI image. Mod authors use the [package guide](../../../../../docs/docs/3_sdk/6_feature_overview/1_openwebui_mods/index.en.md);
operators use the [deployment guide](../../../openwebui.md).

## Where to make changes

| Area | Entry points |
| --- | --- |
| Archive format, publication validation and built-in discovery | [Core mods](../../../../../packages/core/swiss_ai_hub/core/infrastructure/openwebui/mods/) |
| Installation and tenant configuration | [SysAdmin routes](../../../../../packages/sysadmin-api/swiss_ai_hub/sysadmin_api/routes/openwebui_mods/) |
| Compilation and supported imports | [compiler.mjs](compiler.mjs) |
| Native component replacements and shared state | [host_plugin.mjs](host_plugin.mjs), [component_plugin.mjs](component_plugin.mjs), [component_boundary.mjs](component_boundary.mjs) |
| Chat startup progress and the draft typed meanwhile | [chat_startup.mjs](chat_startup.mjs) |
| Browser startup, activation and execution events | [host.mjs](host.mjs), [script_entries.mjs](script_entries.mjs), [lifecycle.mjs](lifecycle.mjs), [executions.mjs](executions.mjs) |
| Tenant backend loading and chat hooks | [mod_runtime.py](backend/mod_runtime.py), [mod_run.py](backend/mod_run.py), [backend_package.py](backend/backend_package.py) |
| Native callable overrides and lazy imports | [callable_registry.py](backend/callable_registry.py), [callable_imports.py](backend/callable_imports.py), [callable_transform.py](backend/callable_transform.py) |
| Global snapshot delivery and worker replacement | [global_mod_client.py](backend/global_mod_client.py), [global_mod_runtime.py](backend/global_mod_runtime.py) |
| Private compiler endpoint | [mod_control.py](backend/mod_control.py) |

## Integration boundaries

`host_plugin.mjs` instruments native component usages and emits the catalog/shared runtime. `request_plugin.mjs`
adds request context and completion readiness to the pinned frontend. `component_boundary.mjs` uses Svelte internals
to restore originals after rendering failures. These adapters require checks against each upstream/Svelte upgrade.

`component_adapters.mjs` adds optional props to three pinned native components: `filterTabs` on SettingsModal,
`canSettings` on SlashCommands and `canConfigureDirect` on TerminalMenu. Defaults preserve native behavior. The
account-menu mod supplies the policy through wrappers; native search, forms and save callbacks remain intact.
The build checks each edited source location and fails on drift. Review these small edits when upgrading Open WebUI.
Changes to these hooks require a host rebuild; changing the mod policy only requires reinstalling the mod.

`install_client_hook.mjs` installs the supported SvelteKit client `init` hook. It stops the build if an upstream hook
already exists or moves, so an upgrade cannot silently discard upstream startup behavior. The hook authenticates
tenant selection with the native cookie, runs `runScripts('bootstrap')`, then loads the shared runtime. Normal
activation runs `runScripts('frontend')` after the native user store is populated. `script_entries.mjs` defines each
entry's compiler capabilities, prerequisites and deadline. Adding an entry requires a manifest field, publication
validation and an actual host invocation; choosing a new name alone does not establish an injection point.

`chat_startup.mjs` tells the AI Hub page that embeds Open WebUI how far the chat has started, so the page can show a
loading overlay and take text while it waits. It runs in the client hook before the tenant wait and needs no mod. The
protocol is `aihub:chat`, version 1, posted only to the bridge's parent origin and accepted only from it:

| Message | Direction | Meaning |
| --- | --- | --- |
| `aihub:chat:started` `{capabilities: {prefill, send}}` | Open WebUI to parent | The host script runs, so the user is signed in to Open WebUI |
| `aihub:chat:draft` `{text, send}` | parent to Open WebUI | The text typed on the overlay so far; `send` once the user pressed Enter |
| `aihub:chat:models` `{count, taken}` | Open WebUI to parent | The model list loaded and the new chat opened; `taken` is the draft handed over, `sent` when it was sent |
| `aihub:chat:shown` `{assistant, footer}` | Open WebUI to parent | After `models`: the `{name, description, icon}` the new chat opens with, or `null`, and the line under its input |

The hand-over happens at the first loaded value of the `models` store, which the `(app)` layout sets before it mounts
the chat page. A draft goes to `sessionStorage['chat-input']`, which the new chat restores; a draft to send becomes a
`query` desktop event, which the new chat fills and submits. Without one, the bridge sets a desktop event of its own
type, `aihub:chat:opened`, which the new chat ignores. `initNewChat` empties `desktopEvent` once it has restored the
draft and taken the query, and only then does the bridge post `models`, so the overlay never uncovers a chat that is
still setting up (seconds on a slow start). A sent message is still not on screen then: Open WebUI asks the server for
the user before it fills the input. So for one, the bridge also waits until the `chatId` store holds the chat the
message made. If that has not happened within 10 s, as on another page or when sending fails, it posts anyway. On every
Open WebUI upgrade check that `initNewChat` still reads both and empties `desktopEvent` whatever its type, that a sent
message still sets `chatId`, and that the layout still sets the models before the chat mounts.

`shown` lets the chat page show the same heading, icon and footer line on its next overlay ([chat_assistant.mjs](chat_assistant.mjs)).
It repeats Open WebUI's `resolveDefaultModelIds` and `resolveLocalizedModel{Name,Description}` (`$lib/utils`), so
compare it with them on every upgrade too. The icon is the image the empty chat shows, from
`/api/v1/models/model/profile/image` or else `/favicon.png`, redrawn as an 80 px PNG data URL
([chat_assistant_icon.mjs](chat_assistant_icon.mjs)): the chat page cannot load it itself, because Open WebUI serves it
only to a signed-in session. It goes out in its own message so that loading it never holds up `models`.

`context.onRequest(handler)` registers middleware on the existing native API bridge. Each handler receives a
standard `Request` and `next`, and returns a `Response`. Registration order follows the tenant's mod list; disposal
removes registrations. `@aihub/mods` exports `fetch` for components that need the same chain. Configuration, assets,
private mod APIs and ordinary global `fetch` stay outside this bridge. No second fetch patch is installed.

`backend/main.py` installs callable dispatch before upstream imports and retains native routes, dependencies,
exception handlers and lifespan. `patch_startup.py` changes the checked ASGI entrypoint in upstream `start.sh`.
The native Function in `infra/deployment/templates/openwebui_functions/aihub_mods.py` dispatches chat hooks. Lazy callable targets bind
when their modules import; publication records their source fingerprints.

`backend/build_callables.py` generates the callable catalog and transformed Python bytecode during the image build,
using the pinned backend and Python version. It replaces inherited upstream bytecode so workers cannot reuse
uninstrumented functions. Workers load the built catalog and reuse Python's bytecode cache; missing or stale bytecode
is transformed on import. A missing catalog stops startup. Rebuild the image when changing the callable adapter or
upstream source.

Native verified-user authentication and AI Hub authorization determine tenant selections. Each asset request
reauthorizes the currently selected publication, including cache hits. Browser view nonces correlate modules/events;
they do not grant access or select backend code. Backend source has no browser delivery route. Keep the main API's
service-token/signed-identity checks distinct from ordinary browser authentication.

`backend/frontend_cache.py` makes HTML and the stable host/runtime entry URLs revalidate after image updates.
Loading/update notices use AI Hub's standard notification stack and ask users to refresh in their browser.
Per-message cleanup preserves unrelated notifications.

`compiler_cli.mjs` is bundled into the image and runs through Playwright's Node runtime. Compilation has a shared
worker lock, a 256 MiB JavaScript heap limit and a 60-second timeout; cancellation reaps the subprocess. Uploaded code
is not executed during compilation. TypeScript is transpiled with syntax diagnostics; semantic type checking is not
included. `backend/initialize.py` prepares bundled publications through SysAdmin without
rewriting tenant settings, and reconciles globally selected packages.

MongoDB stores global mod configuration; SysAdmin serves the committed snapshot. After committing changes,
SysAdmin publishes a Redis notification on `openwebui:mods:changed`. Each worker fetches the committed snapshot on
notification, startup and subscription acknowledgement, including after reconnect, with a sixty-second recovery fetch
and a two-second retry after transient refresh failures. It validates immutable archives before activation. The listener
reuses Open WebUI's cached native Redis client; shutdown closes its own subscription, not the shared client.
Workers report their process UUID, loaded version, startup generation and readiness to SysAdmin every five seconds
independently of refreshes; Redis expires observations after fifteen seconds.

Startup waits until all enabled global mods load. A generation change exits only that worker; the normal
Uvicorn/container supervisor replaces it. The same code runs in Compose and Kubernetes using the existing Redis
instance and configuration. Host volumes contain no authoritative global state, and scale-out cannot activate
uncommitted edits. See the
[shared activation ADR](../../../../../docs/arc42/decisions/2026_12_03_openwebui_mods_shared_activation.md).

## Verification

The parent Dockerfile runs JavaScript and Python checks in the pinned upstream environment. In a prepared upstream
checkout with this directory copied to `aihub-mods/`, run:

```sh
node --conditions=browser --test aihub-mods/tests/*.test.mjs
```

Native tests require the pinned Open WebUI installation and `aihub_mods` on `PYTHONPATH`. The Dockerfile also runs
`tests/native_backend_acceptance.py` in a fresh authenticated interpreter with an in-memory Hub transport.
The Dockerfile generates the callable artifacts before these checks. Before running standalone Python checks,
generate them with the same interpreter:

```sh
python -m aihub_mods.build_callables /app/backend/open_webui
```

Outside the image, replace `/app/backend/open_webui` with the installed upstream package directory.

On a disposable derived host, set the test runner's `OPENWEBUI_MODS_CONTROL_TOKEN` to its SCIM credential before running the
component browser check:

```sh
OPENWEBUI_MODS_URL=http://localhost:18081 pnpm -C e2e exec playwright test component-boundary.spec.ts --config openwebui-mods/playwright.config.ts
```

The component tests cover shared state, bindings, slots, events, cleanup and restoration. Also validate the actual
package with the complete AI Hub login/installation flow; fixture tests alone do not establish deployment acceptance.

The [bundled customization suite](../../../../../e2e/openwebui-mods/customizations/README.md) checks startup locale repair,
native voice recovery, PDF menus, streaming styles and disclaimer rendering against a disposable authenticated host.
