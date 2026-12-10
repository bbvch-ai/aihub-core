# Open WebUI deployment and maintenance

AI Hub's derived Open WebUI image contains the mod compiler and runtime host. System administrators upload and
install mods through SysAdmin; ordinary mod changes need no image build. See the
[administrator guide](../../docs/docs/2_platform/10_chat_ui/16_openwebui_mods/index.en.md) for activation and disclaimer
settings, and the [author guide](../../docs/docs/3_sdk/6_feature_overview/1_openwebui_mods/index.en.md) for the package contract.

## Deploy and initialize

Use the matching Open WebUI host, main API, SysAdmin API and frontends from the release. Compose starts the
`openwebui-mods-init` job after its dependencies. It reuses compatible bundled publications, compiles missing ones
through the SysAdmin installation API, and reconciles installed packages selected globally. Check that the job
finishes successfully before opening chat to users; it can be rerun after a failure. The initializer retries network
errors, HTTP 429 and HTTP 5xx up to fourteen times per operation, with backoff from one to thirty seconds
(five minutes of total backoff, in addition to request time). Other HTTP
errors and host-version mismatches stop immediately. Exhausted retries also exit unsuccessfully; Compose leaves the
failed job stopped for diagnosis instead of restarting it indefinitely. Repair the cause and rerun initialization.
Runtime requests do not compile
missing publications. Native Function registration remains in the independent `openwebui-init` job. Both jobs must
finish successfully before admitting user traffic; application readiness alone does not establish initialization.

Compose and Kubernetes use the same runtime. Set `AIHUB_SYSADMIN_API_URL` on every Open WebUI host to the internal
SysAdmin base URL including `/api/v1`. SysAdmin needs MongoDB, Redis and the same private S3 store as the main API.
SysAdmin and Open WebUI reuse their existing clients against the deployment's Redis instance for mod-change
notifications; no additional service, dependency or configuration is required.
Keep identical host/API releases and credentials across replicas. Scaling identical replicas requires no package
changes or shared mod volume. Replica counts and scaling rules remain deployment settings; this mod support does
not resolve the platform-wide API scaling work tracked in Core issue #1203.

Compose mounts parent-origin configuration at `/app/build/static/aihub-mods.json`. The image installs the client
startup hook; custom deployments need this configuration and an exact AI Hub `parentOrigin`, without a path or trailing slash. Inline
Compose configs require Compose 2.23.1 or newer. Change files under `infra/deployment/templates/` and run
`make generate-compose`; generated files under `infra/configs/` are not source files.

The native host verifies its Open WebUI user and forwards the signed identity to AI Hub for tenant authorization.
The iframe bridge validates the parent origin and window; frontend mods load only in the AI Hub embed.
`OPENWEBUI_SCIM_TOKEN` (passed as `SCIM_TOKEN` to the host) authenticates provisioning, host compilation and the
private SysAdmin snapshot/archive/heartbeat API. These operations share the trusted platform-service boundary; the credential does
not distinguish a provisioning-only caller from a mod administrator.
Traefik excludes `/_aihub/mods/control` and its `/openwebui` alias, including encoded slash forms, from public routing.
Custom ingress must keep those paths and SysAdmin's `/api/v1/internal` private. SysAdmin calls the internal Open WebUI
service address; hosts call the internal SysAdmin address. Public SysAdmin configuration and restart confirmation
retain the existing system-administrator authorization.
Service credentials stay on the backend. Tenant settings are
browser-visible and must not contain secrets.

## Deployment defaults

`OPENWEBUI_MODS_DEFAULTS` is a JSON array of bundled mod IDs, passed identically to the main API and SysAdmin API.
The shipped `.env.dev` and `.env.prod` enable `aihub-chat-disclaimer`, `aihub-account-menu`, `aihub-locale-recovery`,
`aihub-speech-recovery`, `aihub-pdf-export-guard`, `aihub-streaming-indicator` and `aihub-edit-view`. Unset or `[]`
enables no defaults.
Unknown or duplicate IDs are rejected. After changing it, update/restart both API services; no Open WebUI rebuild is
needed.

Bundled packages are discovered from Core's `infrastructure/openwebui/mods/bundled/*/mod.json`. Initial settings come
from their manifests. Any saved tenant configuration, including an empty list, overrides deployment defaults.
Uploaded packages and tenant settings are managed later through SysAdmin. One installed record per ID is stored in
MongoDB; saved selections contain only enablement and settings.

## Builds and upgrades

| Change | Required work |
| --- | --- |
| Add or edit a custom mod | Upload and confirm installation/replacement. Enable new mods and save settings. No image build. |
| Change tenant enablement/settings | Save. New backend operations use the change; open chats offer reload. |
| Ordinary AI Hub update | Run initialization for changed bundled sources. Saved settings/enablement and custom selections remain intact. Reuse the compatible host image. |
| Open WebUI or host adapter update | Build the derived image, check compatibility and behavior, then reinstall compatible custom mods. |

`make -C infra/deployment build-openwebui-image` builds the tag from `compose-config.yml` locally.
`build-and-push-openwebui-image` also publishes it to the registry. Deployments using registry images need that tag
available before pulling it.

For a host upgrade, keep the upstream base image, pristine source commit and Svelte/Python versions aligned with
`docker/open-webui/mods/compatibility.json`. Once the contract is released, bump `host_protocol` for incompatible host/publication contract changes.
The Dockerfile runs compiler/component, native backend and authenticated entrypoint checks. Recheck private component
contracts, callable signatures/decorators, request instrumentation and the startup entrypoint against the new source;
source fingerprints detect drift but do not prove unchanged behavior.

Run the host's [test instructions](docker/open-webui/mods/README.md#verification) and exercise the deployed combination:
login, tenant switching, both chat layouts, shared stores/context, native settings/admin access, mod failure/cleanup,
new and multi-model chats, regeneration and cancellation. For full-stack mods, also check an older open tab against a
new backend publication. Recheck the compatibility workarounds below. A mod rollback does not undo upstream database
migrations.

Package replacement changes the installed code for every scope using its ID, without rewriting settings. Failed
validation/compilation leaves the old record intact. Immutable central archives are retained: immediate deletion can
break another replica, an admitted request or an installation whose catalog update has not completed. Automatic
collection is separate work. Keep source ZIPs outside the platform for manual rollback. There is no session draining;
schedule changes accordingly. Loaded Python packages remain in worker memory until shutdown.

Before an incompatible host upgrade, disable global selections, save and confirm the required restart, then verify
that the old deployment has recovered. Upgrade the matching host and Core services, reinstall/reconcile packages,
re-enable the selections and apply them. A new host with incompatible enabled global code stays unready and cannot
provide the compiler through a readiness-filtered Kubernetes Service. Disabling first avoids this dependency.

## Global changes and recovery

Global state has three distinct views: saved desired settings, a committed configuration/startup generation, and
recent worker observations. MongoDB stores desired and committed snapshots together with compare-and-swap updates.
After committed state changes, SysAdmin publishes a notification on Redis channel `openwebui:mods:changed`.
Each worker subscribes independently and fetches the committed snapshot on a notification, at startup and when
its subscription is acknowledged, including after reconnect. A recovery fetch every sixty seconds covers missed
or unpublished notifications; transient refresh failures retry after two seconds. Failed publication does not
undo an accepted commit. Workers fetch hash-verified archives from the shared private store.
New and replacement workers load only the committed snapshot, including during scale-out with empty local caches.

Ordinary global callable changes are committed on save and reach new work without a restart. While startup changes
are pending, all saved global changes wait together. Confirming **Restart to apply saved changes** commits that
exact version and advances the startup generation once. Retrying the same version is idempotent; stale confirmations
are rejected. Each worker observing a new generation exits itself. Uvicorn replaces workers in multiworker mode;
Compose's `restart: always` or Kubernetes' pod restart policy replaces a single worker. No Docker socket, Kubernetes
API permission or parent-process signal is required. Use the supplied Uvicorn entrypoint and supervision.
Restarts are disruptive and may interrupt active chats/jobs or skip shutdown cleanup. Schedule a maintenance window.
This does not provide uninterrupted mixed-release rollout or coordinated draining.

An enabled global mod that cannot load keeps a new worker unready. Native lifespan failures also prevent readiness.
The `/_aihub/mods/ready` probe requires successful global initialization and the native `/ready` database/Redis checks;
use it for readiness, not a liveness policy that would repeatedly restart workers waiting for configuration.
A running worker retains its loaded state during a temporary SysAdmin outage. A cold worker waits for authoritative
state; it never activates a stale local configuration. Failed live activation retains prior handlers and reports
unready until corrected. An already-serving worker can continue requests with those prior handlers. A shared-port
probe in a multiworker container may reach a healthy peer, so it cannot establish every worker's state; use the
individual reports and actual deployment inventory as well. Tenant-mod failure behavior is unchanged.

SysAdmin remains available when every Open WebUI worker is down. Disable/remove a failing global selection or correct
its settings, save, and confirm if startup changes are pending. Reinstalling new code still needs a healthy compiler.
After recovery, verify deployment readiness and a real chat. The UI distinguishes an accepted restart confirmation
from recovery: workers report every five seconds independently of configuration refreshes, and their rows expire
after fifteen seconds. Reports do not establish the expected replica/worker count.
No reports means unknown, and a status-service outage may also produce no reports. Compare observations with the
deployment's actual inventory; one healthy worker is not proof of fleet completion.

## User-facing QC

QC exercises the product through the UI as administrators and ordinary chat users. Engineering prepares two test
tenants, separate user sessions, and clearly labeled test packages with distinguishable versions and an intentional
startup failure. Use a test environment; the failure package is not for production.

| Try to break this workflow | Expected user-visible behavior |
| --- | --- |
| Enable, configure and disable a tenant mod; enter invalid values | Valid saves survive a reload. Invalid values cannot be saved. The other tenant keeps its own settings. |
| Edit settings in two admin tabs, then save both; install a package while the second tab has unsaved edits | The stale save reports a conflict and retains the draft. It cannot silently overwrite the first tab's settings. |
| Upload an invalid ZIP, cancel an upload, and replace an installed package | Errors explain the failed action. Cancelling or failing installation preserves the installed package. Replacement requires confirmation and preserves saved settings. |
| Keep a chat open while its mod changes; type a message before reloading | The chat offers a reload without forcing one or discarding the message being typed. A new/reloaded chat uses the saved changes. |
| Apply a global startup change, including the prepared failure package | The confirmation warns about interruption. An accepted request is distinct from recovery. Failed startup remains visible, and the administrator can disable the failing selection through SysAdmin. Missing reports never appear as success. |
| Switch tenants, accounts and UI languages; use narrow windows | Tenant changes stay tenant-specific; global changes affect both tenants. Ordinary users cannot administer mods. Forms, warnings and controls remain readable and usable. |
| Continue normal chat use with mods enabled | New chats, multi-model chats, regeneration, cancellation, PDF export, voice and allowed settings remain usable. Check both chat layouts and the reload/recovery paths. |

## Engineering release checks

The derived-image build runs the host/compiler and authenticated native checks. The
[`Open WebUI Mods` workflow](../../.github/workflows/test-openwebui-mods.yml) also runs the disposable browser fixture.
Run `make test` in `packages/sysadmin-api` and `packages/sysadmin-web` for API concurrency/recovery and UI behavior
checks. UI behavior tests use compiled components and fixture API responses; they do not establish browser or
identity-provider acceptance.

Before releasing the matching Core, host and deployment configuration, use a disposable tenant and test packages
in the target test environment. Run the same acceptance cases for Compose and Kubernetes:

| Case | Required result |
| --- | --- |
| Initialization and routing | Both initialization jobs finish; public control/internal paths are rejected; authenticated private snapshot retrieval, compilation and real chat work. |
| Identical replicas, 1 → multiple → 1 | Cold caches and independent volumes load the same committed state. Pending startup edits stay pending. Tenant access checks work regardless of the responding API/host replica. |
| Save and apply | Concurrent settings saves have one winner; a stale draft remains a conflict after installation. Repeating the same restart confirmation does not advance the generation again. |
| Concurrent installation | Two first installs of different packages with the same ID produce one success and one replacement-confirmation conflict. Neither deletes the other's archives. |
| Failed global initialization | A deliberately broken test package blocks new workers. SysAdmin can disable it while every host is unready, including when its archive is unavailable. Corrected state restores readiness and chat. |
| Authority outage | Loaded workers retain their configuration; new workers wait. Restoring SysAdmin/storage lets them recover without activating desired-only edits. |
| Notification recovery | Every worker refreshes after a committed change. Reconnecting subscriptions fetch current state; the sixty-second recovery fetch covers missed or failed publication. Worker reports continue independently. |
| Worker replacement and observations | Verify single-worker container and multiworker supervision where used. Check every expected worker against deployment inventory; expired reports never imply fleet completion. |
| Restore and compatible upgrade | Restore MongoDB and S3 together and verify real requests. Exercise the documented disable/apply/upgrade/reinstall sequence before an incompatible host change. |

Local tests and chart renders do not establish ingress-controller behavior, real storage/identity integration or
production capacity. The deployment owner verifies these and any native Open WebUI scaling constraints before
increasing replicas. Whole-platform API scaling remains separate acceptance work.

## Persistence and backups

Back up these together:

- Tenant metadata, including saved mod selections/settings, and the MongoDB `openwebui_mods` and
  `openwebui_mod_global` collections.
- The private S3 `openwebui-mods` bucket, containing source and compiled archives.

Include the bucket explicitly; database backups do not cover S3 bytes. Restore the database and archives together,
with Open WebUI stopped and a compatible host image. Global mod authority is not stored in `DATA_DIR/aihub-mods/`;
that directory holds disposable compiler work. Loaded packages use disposable process-local caches. Redis worker
heartbeats are derived observations and need no backup. Verify restored workers and real requests before reopening
traffic. Keep normal Open WebUI application/database backups separately.

## Bundled customizations

These packages live in Core's `infrastructure/openwebui/mods/bundled/` and use the same installation and lifecycle as
uploaded mods. Check their upstream dependencies when upgrading Open WebUI:

| Package | Upgrade check |
| --- | --- |
| `locale-recovery` | Bootstrap repairs unsupported saved locales before native i18n. Compare `locales.json` with upstream `src/lib/i18n/locales/languages.json`; preserve shipped codes and French fallback. |
| `speech-recovery` | A request handler supplies a silent clip only for failed voice-mode speech requests. The native CallOverlay wrapper displays the localized status. Check its props/events and that a failing TTS service returns the call to listening. |
| `pdf-export-guard` | Native menu wrappers share the selected chat's export policy through Svelte context. Check toolbar and sidebar menus, including a sidebar chat different from the open one. Single-model PDF and text/JSON export must work. Remove the guard once upstream PDF retains all side-by-side answers. |
| `streaming-indicator` | A lifecycle-owned stylesheet replaces the pulsing bar with dots. Check response selectors, competing progress, reduced motion and disposal. |
| `chat-disclaimer` | A lifecycle-owned renderer adds text below the composer. Check both chat layouts, wrapping, populated native footers, locale changes and disposal. |
| `account-menu` | Removes redundant account controls while preserving admin access. Check the native sidebar, allowed admin tabs and About, empty section headings, and blocked settings entry points for ordinary users. |
| `edit-view` | Replaces `OutputEditView.svelte` and keeps its `output`/`onChange` contract. Borrows the native `Markdown.svelte` (HTML and remote content off) and `RichTextInput.svelte` by catalog ID, falling back to plain text and a textarea when either has not loaded. Check thoughts, tool calls and their results stay read-only, that saving an unedited answer leaves `output` unchanged, and that an edit changes only its `message` item, citations and tables included. |

The [customization browser suite](../../e2e/openwebui-mods/customizations/README.md) uses an authenticated disposable
native host and the actual bundled archives. Also verify the real AI Hub login, installation, tenant switching and
settings flow before release.
