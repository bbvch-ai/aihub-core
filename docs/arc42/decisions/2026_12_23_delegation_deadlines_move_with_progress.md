# Delegation Deadlines Move With Progress

## Context

An agent asked from the tool loop had a fixed time to answer, 180 seconds by default. A Knowledge Extraction Agent that
reads a few hundred documents needs longer, so its caller gave up while it was working, stopped it, and the user got
nothing (#2805). No fixed value fits: one long enough for a thousand documents makes the user wait as long for an agent
that hangs.

## Decision Drivers

- *Working and hanging are told apart*: only the second ends the wait early.
- *Bounded*: a wait always ends, also for an agent that never finishes but keeps showing something.
- *Survives restarts* of either side, as the fixed deadline does.
- *Other requests unchanged*: a fixed deadline stays the default.

## Decision

- `AgentInTheLoopRequestEvent.max_timeout_seconds` (default `None`) makes the deadline a moving one: `timeout_seconds`
  is then how long the delegate may show no progress, `max_timeout_seconds` how long the caller waits in total.
- **Progress is what the delegate already shows**: a step starting, or any event its `EventDisplayer` publishes. Agents
  report nothing extra.
- **The delegate moves the deadline.** `AgentDelegation.deadline` carries the schedule subject, the timeout event and
  the latest moment. `InTheLoopDeadlines.extend` publishes the timeout event again on that subject; NATS keeps one
  schedule per subject, so it replaces the pending one. At most once per 10 seconds or a quarter of `timeout_seconds`,
  whichever is shorter, per request and replica. Failing to do so is logged and never fails the delegate's work.
- **The whole chain waits.** When A asks B and B asks C, C's progress moves both deadlines.
- A timeout that fires at the maximum carries `max_timeout_seconds`, so the caller can say the agent was still working.
- The tool loop's calls use it: 180 seconds without progress, and *Longest Wait (Minutes)* on the profile, default 10.
- `max_parallel_extractions` defaults to 12 instead of 4, and the templates extract with Kimi-K2.6. On 230 sample
  invoices it returned a row for every one, where Qwen3.5-122B returned none for 7 to 9.

## Consequences

- Saved profiles wait longer without being edited. Their *Model Calls at Once* and extraction model stay as saved.
- An agent that loops while showing something holds its caller until the maximum.
- An agent that works silently for longer than `timeout_seconds` is still given up on.
- Reading a thousand documents can take longer than the default maximum; the answer then names the setting to raise.
- A delegate reporting progress just as its answer settles the request can arm the timeout again. It fires for a settled
  request and is dropped, as `InTheLoopDeadlines.settles` does for any loser.
- Three times the calls at once is up to three times the load of one extraction on the model provider.
