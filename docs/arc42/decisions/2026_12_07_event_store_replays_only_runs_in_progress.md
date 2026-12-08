# The Event Store Replays Only the Runs in Progress

## Status

Accepted (bbvch-ai/aihub-core#2500).

## Context

Every agent process and every process dispatcher fills its `JetStreamEventStore` at startup by replaying control
events from the class's JetStream stream. The replay read every control event of the class, from the start of the
stream, with `DeliverPolicy.ALL`. Control and display events share one stream per class, so to serve that filter
NATS loads every storage block into memory, including the display data it then discards.

When the agents of a tenant restarted, NATS memory rose by 1.2 to 1.3 times the stored stream data within a minute.
In two tenants this exceeded the container limit and NATS was OOM-killed. The OOM kill restarted the agents, and their
second replay pushed NATS back up. The local reproduction in the issue shows the same effect: replaying an 870 MiB
stream adds about 900 MiB to NATS, and replaying only its last tenth adds 67 to 87 MiB.

Almost all of that history is not needed. The event store is read only to decide which steps of a running run are
ready, and a run's events are deleted from it at teardown. The replay still brought back every finished run of the
last 30 days, and kept them in process memory for the cache's TTL.

The live subscription also used `DeliverPolicy.ALL`, nats-py's default, so each process read the history a second
time.

## Decision Drivers

- NATS memory at startup must scale with the runs in progress, not with the stream.
- A run in progress must keep all its events across a restart, including a NATS restart and an agent restart while
  no process of the class is running.
- No change to the stream layout, the event protocol or the dispatchers' teardown logic.

## Decision

The processes of a class share an `InProgressRunRegistry`, a Redis sorted set per stream
(`event_store_in_progress_runs:<stream>`). It maps each run in progress to the stream sequence of its start event.

- **Recording.** A start event is recorded by every process whose live subscription receives it, and by the process
  that handles it from the work queue (`ensure_event_stored`). `ZADD LT` keeps the lowest sequence, so the order of
  those writes does not matter.
- **Forgetting.** `JetStreamEventStore.delete_all`, which both dispatchers call at teardown, removes the run. A run
  whose `StepStore` marker says it completed or crashed is never recorded, so a start event redelivered after the
  teardown cannot put it back. Such runs found in the registry at startup are forgotten; a crashed process
  walkthrough is marked but not deleted, so this is how it leaves the registry.
- **Initialising.** An empty registry means "no run in progress" only after a full replay has filled it. A marker key
  (`event_store_in_progress_runs_initialised:<stream>`) records that. While it is missing, on the first start after
  this change and after Valkey has lost its data, the store replays the whole stream once. The replay then records
  every run that started within it and has not ended, and sets the marker.
- **Replaying.** At startup the store subscribes to new events first (`DeliverPolicy.NEW`), then replays the stream's
  last `REPLAY_TAIL_MESSAGES` (10,000) messages with `DeliverPolicy.BY_START_SEQUENCE`.
- **Keeping.** After the replay it keeps a run only if it is recorded or started within the replay, and has not ended
  within it. Other runs began before the replay's start and are not in progress, so their partial history is dropped.
- **Loading on demand.** A recorded run that started before the replay has only its latest events in the store, so
  those are dropped too. When the run's next event arrives, `EarlierRunLoader` loads the run's control events alone,
  from its recorded start sequence, through a consumer filtered to that run's subject
  (`AbstractStreamTopicManager.get_subject_for_control_events_of_execution_context`). NATS finds those messages through
  its subject index: loading a run that started at the first message of a 434 MiB stream raised NATS memory by 1 to 2
  MiB. A run that never continues, such as an abandoned form or a run stranded by a killed pod, costs nothing.

The tail covers start events that no process has recorded yet: one published just before this process subscribed,
or one published while no process of the class was running. If a handled event never arrives on the subscription,
because it lies further back than the tail, `ensure_event_stored` stores it directly after its timeout instead of
leaving the run without it.

The replay also corrects the registry:

- a run that ended within the replay but is still recorded is forgotten, for example a crashed process walkthrough,
  which `ProcessDispatcher` does not tear down;
- a run that started within the replay but was never recorded is added;
- a run whose start event the stream's `max_age` has deleted is forgotten.

## Consequences

- On restart NATS loads only the stream's tail, however old the runs in progress are. Measured locally against the
  production NATS image, through the real event store, with 4 processes starting together on a 434 MiB stream holding
  197 runs in progress, 96 of them started at the very beginning: NATS memory rose by 44 MiB, including each process
  loading the oldest run when it resumed. A full replay (`main`) raised it by 504 MiB, and replaying from the oldest
  run in progress, this decision's first form, by 312 MiB.
- A run that started before a restart resumes about a second later, while its history is loaded.
- The first start after the upgrade still replays the whole stream, once per stream, as every start did before. Every
  later start is bounded. Rolling the change out while NATS has its current memory limit is no worse than a restart
  today.
- A replay no longer brings finished runs back into memory. Runs that finish while a process is running are still
  kept until the cache's TTL by every process but the one that tears them down, because each process stores every
  control event its subscription delivers; that is unchanged by this decision.
- Runs that never end stay in the registry until their start event expires from the stream (30 days). They cost one
  Redis entry each and nothing at startup, so the registry needs no maximum run age. Deciding how long a
  human-in-the-loop run may stay open remains a product question, but it no longer bounds NATS memory.
- Valkey becomes part of what a replay depends on. If its data is lost, the run contexts of the runs in progress are
  lost with it, so those runs could not continue anyway.
- Lowering the streams' `max_age` stays out of scope: it would delete history that runs in progress still need.
