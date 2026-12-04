# Shared Open WebUI mod activation and worker replacement

## Context

Local global-mod files and a PID 1 signal couple activation to one container. Replicas with independent volumes can
observe different selections; replacing a pod must not activate an administrator's unconfirmed startup edits.
Immediate archive deletion also races installations and requests on other replicas. Kubernetes integration must
reuse the Core mechanism while leaving replica counts and rollout control with deployment operators.

## Decision Drivers

- One runtime and operator workflow for Compose and Kubernetes.
- Identical-release replicas and disposable mod caches, with no per-package scaling configuration.
- Explicit maintenance cutovers; disruptive restarts are acceptable.
- Recovery through SysAdmin when all Open WebUI hosts are unready.
- Minimal mechanisms using existing MongoDB, S3, Redis and process supervisors.

## Decision

Keep desired and committed resolved configurations, their startup signatures, a startup generation and a CAS
revision in one MongoDB document. References point to immutable source/publication archives in private S3. Ordinary
edits commit on save when the startup signature matches the committed signature. Pending startup changes hold the
whole desired configuration. An explicit confirmation commits the exact saved version and advances the generation
once. Repeated confirmation of that version is idempotent; concurrent stale saves/confirmations fail.

The existing independent SysAdmin API serves committed state and archives through service-authenticated internal
routes. After committed state changes, it publishes a notification on Redis Pub/Sub channel
`openwebui:mods:changed`. Every Open WebUI worker subscribes and fetches committed state on notification, startup and
subscription acknowledgement, including after reconnect. A recovery fetch every sixty seconds covers missed or
unpublished notifications; transient refresh failures retry after two seconds. MongoDB remains authoritative, so
failed publication does not undo an accepted commit. This reuses the existing clients and each deployment's Redis
instance, without new dependencies or deployment configuration.

Before activating a changed configuration, workers verify archive hashes, host compatibility and callable
fingerprints. A worker retains its startup generation until exit; a changed generation causes a hard self-exit.
Uvicorn replaces child workers; the container restart policy replaces a single worker. No orchestrator API, Docker
socket, parent PID handling or deployment-specific runtime
branch is needed.

Cold startup waits for authoritative state and successful initialization of every enabled global mod. A live worker
may retain its loaded configuration during a temporary authority outage. Failed activation preserves prior handlers
and reports unready. Native lifespan and database/Redis readiness remain required. SysAdmin can disable/remove
failing selections or correct settings independently of host health; installing new code still needs a healthy
host compiler. Tenant failure isolation is unchanged.

Workers report a process UUID, instance/PID, loaded version, startup generation, readiness and error every five
seconds, independently of configuration refreshes. Redis expires each observation after fifteen seconds. These
reports are not expected membership or proof of fleet completion.
UI state separates save, commit acceptance and observed recovery; absent observations remain unknown. Deployment
tooling supplies the actual inventory and controls traffic admission.

Retain immutable archives. Safe collection and uninterrupted mixed-release activation are separate requirements.
The contract remains unreleased and `host_protocol` remains 1; no migration or legacy authority path is introduced.
Core owns runtime behavior. Charts supply matching images, endpoints, credentials, private routing, readiness and
bounded initialization jobs. Both native registration and mod initialization must complete before user traffic.

## Consequences

Identical replicas can scale or be replaced without shared mod volumes. Desired-only edits never become startup
inputs accidentally. Startup now depends on SysAdmin/MongoDB/S3 availability; existing loaded workers can continue
during temporary outages. Hard exits may interrupt work and skip cleanup, so activation belongs in maintenance
windows. Cross-release rolling availability and whole-platform API scaling are not claimed (Core issue #1203).

Backups include the global MongoDB record and immutable S3 archives together. Worker observations and local compiler
files are disposable. Before incompatible host upgrades, disable/apply global selections and verify recovery;
upgrade, republish, then re-enable/apply. This permits the compiler to become ready without adding a separate
unready-host routing mechanism. See [deployment and recovery](../../../infra/deployment/openwebui.md).
