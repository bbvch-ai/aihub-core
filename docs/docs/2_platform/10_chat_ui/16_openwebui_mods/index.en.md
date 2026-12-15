---
title: Open WebUI modifications
---

# Open WebUI modifications

**Open WebUI modifications**, or mods, let system administrators adapt the chat interface and its backend behavior.
A mod can add controls, replace a component or change how a request is handled. Custom mods are uploaded as source
ZIP files and prepared for the running Open WebUI instance without rebuilding its container.

## Choose mods for a tenant

In SysAdmin, open Tenants, choose a tenant, then open Open WebUI settings. The catalog is shared across tenants;
enablement and settings are saved separately for each tenant.

For a custom mod:

1. Choose Upload ZIP and select the package supplied by its author.
2. Choose Install, or confirm Replace installed mod if its ID is already installed.
3. Enable the mod, edit the controls under Settings, and Save.

Installation checks and compiles the package using the running Open WebUI host. A failed upload stays in the dialog;
closing it discards the attempt. The installed package remains unchanged, and a failed first installation adds no row.

Each mod has one installed version shared by all tenants. A successful replacement updates that same row and keeps
saved settings and enablement. If those values no longer meet the new form's rules, ordinary field validation guides
the edit. Disable the mod and Save if it should stay inactive. Toggle changes always apply to the installed version.
To restore earlier code, upload its ZIP again; there is no version history or rollback button. Keep your source ZIPs.

New mods start disabled. Failed settings saves retain unsaved edits; if another administrator changed the settings,
reload the page and review the saved configuration before retrying.

::: warning Trusted code and settings
Only system administrators can upload, install and configure mods. Mods run with application capabilities in users'
browsers or inside Open WebUI; they are not sandboxed. Enable code you trust. Tenant settings are delivered to the
browser, so do not put passwords, tokens or other secrets in them.
:::

## When users see changes

Open chats keep their current interface until reloaded. They check for changes every 30 seconds and when users return
to the tab or reconnect, then offer a reload notice. Saving does not force a reload while someone is typing.
New backend operations use the saved configuration; requests already running retain their selected code and settings.

An import, activation or component-rendering failure disables the affected frontend mod and offers a reload notice.
Saved enablement remains unchanged. Tenant backend import/filter-construction failures are logged and skip that
instance. An enabled global mod that fails to initialize keeps a new Open WebUI worker unready and appears in worker
status. Exceptions during backend operations follow Open WebUI's normal error handling.

## Configure the chat disclaimer

The supplied Chat disclaimer mod displays a short note below the chat input. Open Settings, choose DE, EN, FR or IT
and edit the Disclaimer field. Each translation accepts plain text of up to 100 characters.
The note follows the AI Hub language, falling back to German and then the first nonempty translation. Invalid text
settings prevent this mod from activating. Disable the mod to hide the note.

The shipped deployment defaults enable Chat disclaimer, Account menu cleanup, Saved language recovery,
Voice reply recovery, Multi-model PDF export guard, Streaming indicator and Answer-only editing. Operators can change
which bundled mods start enabled;
once a tenant saves its own configuration, that saved configuration takes precedence. Bundled mods show Updated with
AI Hub and follow the installed release while keeping saved settings and enablement.

The Account menu cleanup mod removes the duplicate Open WebUI account display. Admins get a direct Admin Panel
link; their Settings dialog keeps admin tabs and About, excluding Authentication, Connections and Database.
Other users cannot open the Settings dialog.

The Answer-only editing mod changes what **Edit** offers on an answer. Only the answer text can be changed, and it is
edited formatted, as it reads in the chat. The agent's thoughts and tool calls stay visible above it, formatted and
read-only: each tool call shows its arguments and its result, and a result never runs HTML or loads remote content.
Saving changes nothing but the answer text. An answer whose text is the same as when it was opened, even after moving
the cursor through it, is saved exactly as it was stored; formatting applied with the toolbar counts as a change. The
JSON editor of the native view is removed. Disable the mod to get the native editor back.

## Changes across all tenants

Global Open WebUI manages backend callable overrides and startup behavior across tenants, including work without a
signed-in user. Frontend changes still require tenant activation. Each page offers packages eligible for its scope.
Saved global selections remain visible for disabling even if a replacement package no longer supports that scope.
Uploading a global-only package from a tenant page opens the global page after installation. Updating a package's
scope preserves saved choices but never automatically enables it in a different scope.

Ordinary global changes apply without a container restart. If startup changes are pending, all saved global changes
wait until you confirm Restart to apply saved changes. An installation warning about global activation means the
package was installed, but global selection could not be updated; use the installation/reconciliation operation again
after resolving the warning.

The page distinguishes saved settings, the committed configuration and startup generation, and recent worker reports.
Restart confirmation means the change was committed; recovery is shown separately. Reports expire and do not represent
the deployment's expected worker count. No reports means readiness is unknown. Operators verify the actual deployment
before returning it to service.

Restarting affects all tenants and can interrupt chats or background jobs; arrange a suitable maintenance window.
New or replacement workers use only committed settings. If a global mod prevents startup, SysAdmin remains available:
disable/remove the failing selection or correct its settings, save, and confirm a restart if requested. The operator
should inspect Open WebUI logs and verify readiness and a chat after recovery. Installing replacement code requires
a healthy host compiler.

See [Writing Open WebUI mods](../../../3_sdk/6_feature_overview/1_openwebui_mods/) for the package contract and
the repository's [deployment guide](https://github.com/bbvch-ai/aihub-core/blob/main/infra/deployment/openwebui.md)
for initialization, upgrades and recovery.
