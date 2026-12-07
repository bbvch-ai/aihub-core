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
  teardown cannot put it back. Such runs found in the registry at startup are forgotten before the replay range is
  chosen; a crashed process walkthrough is marked but not deleted, so this is how it leaves the registry.
- **Initialising.** An empty registry means "no run in progress" only after a full replay has filled it. A marker key
  (`event_store_in_progress_runs_initialised:<stream>`) records that. While it is missing, on the first start after
  this change and after Valkey has lost its data, the store replays the whole stream once. The replay then records
  every run that started within it and has not ended, and sets the marker.
- **Replaying.** At startup the store subscribes to new events first (`DeliverPolicy.NEW`), then replays with
  `DeliverPolicy.BY_START_SEQUENCE` from the lower of the oldest recorded run and the start of the stream's last
  `REPLAY_TAIL_MESSAGES` (10,000) messages.
- **Keeping.** After the replay it keeps a run only if it is recorded or started within the replay, and has not ended
  within it. Other runs began before the replay's start, so they ended long ago, and their partial history is dropped.

The tail covers start events that no process has recorded yet: one published just before this process subscribed,
or one published while no process of the class was running. If a handled event never arrives on the subscription,
because it lies further back than the tail, `ensure_event_stored` stores it directly after its timeout instead of
leaving the run without it.

The replay also corrects the registry, so a missed write costs at most one full replay:

- a run that ended within the replay but is still recorded is forgotten, for example a crashed process walkthrough,
  which `ProcessDispatcher` does not tear down;
- a run that started within the replay but was never recorded is added;
- a run whose start event the stream's `max_age` has deleted is forgotten.

## Consequences

- On restart NATS loads the blocks from the oldest run in progress onwards, not the whole stream. Measured locally
  against the production NATS image, on a 434 MiB stream with 101 runs in progress, replaying through the real event
  store raised NATS memory by 24 to 37 MiB, against 292 to 392 MiB for a full replay.
- The first start after the upgrade still replays the whole stream, once per stream, as every start did before. Every
  later start is bounded. Rolling the change out while NATS has its current memory limit is no worse than a restart
  today.
- A replay no longer brings finished runs back into memory. Runs that finish while a process is running are still
  kept until the cache's TTL by every process but the one that tears them down, because each process stores every
  control event its subscription delivers; that is unchanged by this decision.
- How far back the replay goes depends on the oldest run in progress. In-the-loop deadlines may last up to 28 days
  (`InTheLoopTimeoutEvent.MAX_TIMEOUT_SECONDS`), and a run waiting on a request without a deadline may wait until its
  events expire. Such a run moves the replay's start back to its start event, up to the full 30-day stream. A run that
  hangs without ever ending does the same until its start event expires. So the registry has no maximum run age of its
  own. The startup log names the replay range and the number of runs in progress, so a run that pins the start can be
  found. A maximum run age, or moving control events into a stream of their own, would bound this further. Both need
  a product decision on how long a human-in-the-loop run may stay open.
- Valkey becomes part of what a replay depends on. If its data is lost, the run contexts of the runs in progress are
  lost with it, so those runs could not continue anyway.
- Lowering the streams' `max_age` stays out of scope for the same reason as a maximum run age.
