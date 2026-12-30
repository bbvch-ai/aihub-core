# Notices Shown Apart from the Answer

## Context

Agents tell the user things about how an answer came about: collections the user may not read were not searched, an
attached file or a linked page could not be read, personal data was anonymised, a tool loop stopped at its limit. They
wrote these as `ChunkEvent`s, so every chat client put them into the answer text. People read "*Not searched, because
you do not have access: …*" as what the model said, and the model, told to "tell the user so", repeated it in other
words.

Errors had the same problem one level up. The Admin UI showed a failed save as a toast with a title and raw lines, and
the OpenWebUI pipe wrote refusals and agent failures into the answer as a `> [!CAUTION]` block.

The clients differ in what they can show. Each was checked before deciding:

- **OpenWebUI 0.12.5** (checked in the running container's built frontend and backend): a pipe's `embeds` event sets the
  message's `embeds`, which the backend persists and the frontend draws above the answer, each in a sandboxed iframe
  that runs scripts and sizes itself from an `iframe:height` message. `chat:message:error` sets the message's red error
  banner. Both stay apart from the content the model wrote.
- **Teams** replies can be Adaptive Cards, whose containers have a `warning` style.
- **Slack** replies can carry blocks; a `context` block reads as secondary text.
- **The OpenAI-compatible API** has no field for this; clients ignore fields they do not know.

## Decision Drivers

- A notice must never be part of the answer text, in any client, so neither the user nor the model mistakes it for the
  answer.
- One event every client renders in its own way, rather than one convention per agent.
- The OpenAI-compatible API stays OpenAI's: a response without notices is byte-for-byte what it was.
- A failure is not a notice: it ends the run as an `ExceptionEvent` and is shown as an error.

## Decision

1. **`NoticeEvent`**, a display event in core (`events/agent/display/notice_event.py`): `kind` (`NoticeKind`),
   `severity` (`info` or `warning`), a localized one-line `message`, `items` (the resources concerned, by the names the
   user knows) and an optional localized `hint`. Agents send it with `EventDisplayer.display_notice(...)`; it is in the
   API's `DisplayEvents` union. Steps a model may run many times in one answer show each distinct notice once per run
   (`RunNotice.show_once` in `packages/agent`).
2. **Agents send notices, never notice chunks.** The texts the model reads keep saying what was not searched or read,
   but no longer ask it to tell the user, and say the user already sees it. The Jira Assistant's answer prompt is an
   exception, stating its notes as facts only; see ADR
   `2026_12_17_jira_agent_validates_model_written_jql_alone_and_refuses_oversized_selections`.
3. **Each client renders it apart from the answer:**
   - OpenWebUI pipe: one card per notice in the message's `embeds` (amber for warnings, lock icon for access, items as a
     list, hint under a divider, dark mode through `prefers-color-scheme`). Agent failures and refused requests are sent
     as `chat:message:error` instead of a `[!CAUTION]` block.
   - API chat completions: an `aihub_notices` array (`kind`, `severity`, `message`, `items`, `hint`) on the JSON
     response and on the stream's final chunk, present only when there are notices. `content` stays the answer.
   - Teams: an Adaptive Card with the answer and one `warning` (or `emphasis`) container per notice. Slack: the answer
     section and one `context` block per notice.
   - Admin UI: a `NoticeEvent` component in the event history.
4. **Refusals carry a structured `detail`.** A 403 naming what was refused (models, assistants, configurations) answers
   `{message, items, hint}`; a refused configuration keeps its `violations` next to them. On the OpenAI routes,
   `error.message` lists the items and the hint under the reason, since OpenAI clients read only that. The Admin UI
   renders every error toast with one layout: the failed action as title, the reason, the items as a list, and the hint
   under a divider.

## Consequences

- An agent author adds a notice with one call and gets it shown properly in every client; a new `NoticeKind` value is
  the only change a new kind of notice needs.
- `aihub_notices` is an extension of the OpenAI response format. OpenAI SDKs ignore it; the platform's own clients read
  it. Renaming or reshaping it is a breaking API change.
- A RAG run without any accessible knowledge answers with an empty text and a notice naming the collections. Its stop
  event still carries the reason and those names as `answer`, so a delegating agent learns why; the OpenWebUI pipe
  recognises the stop's `no_accessible_knowledge` reason and does not put that text back into the answer.
- The tool loop's "stopped early" note no longer reaches the next turn's history. Chat clients send back the answer text
  they showed, so a note kept in the answer would have to be shown as answer text again; the calls behind the answer are
  still put back on the next turn (`EarlierToolTurns`), so the model still sees how far it got.
- A notice repeated by a delegated run is shown once in every client: `ChatService` and the OpenWebUI pipe both drop a
  notice whose kind, message and items they have already shown for the answer.
- OpenWebUI's iframe cannot see the theme the user picked, only the system's colour scheme, so a user forcing a light
  theme on a dark system sees a dark card. Its backgrounds are opaque, so it stays readable on either page.
- Slack answers with notices are sent as blocks, which need their own mrkdwn: `&`, `<` and `>` are escaped, and bold,
  italics, headings and links are converted. Tables and code blocks are sent as they are.
- The 403 `detail.message` of model and assistant refusals no longer names the resource; `items` does.
- **Amended 2026-12-22 (the Jira Assistant's notes):** an agent another agent may ask keeps what its notices said on its
  stop event, in `LLMStopEvent.notes` (and so `RefusalStopEvent.notes`), in the run's locale. A tool-called agent runs
  on its own thread, so its cards never reach the calling agent's user, and without a copy the calling model would lose
  what the user of the called agent was told. Clients show the answer from `output_messages` and never read `notes`.
  `answer_text()` returns the answer alone, as on every other stop event; code that wants the notes reads `notes`.
  `AgentTools`, the reader the notes are kept for, hands them to the calling model after the answer under the line
  "Notes on how this answer came about, not yet shown to the user:" (`agent.agent_tools.result.notes`), so it does not
  take them for what its own user already knows; a refusal keeps its `{"reason", "answer"}` shape with the labelled
  notes inside `answer`, and an answer given in a response schema stays its JSON alone. Three kinds were added for the
  Jira Assistant: `answer_cut_short`, `fields_not_read` and `query_reading`. Forwarding a tool-called agent's notices to
  the calling agent's user is a separate change.
- **Amended 2026-12-23 (when RAG names collections left out):** the RAG and Expert RAG agents showed the
  `skipped_knowledge` notice on every question once a profile held one collection the user may not read, also when the
  readable ones answered it, so the notice said nothing about the question and people would learn to ignore it. They now
  show it only when the sufficiency guard finally finds the readable knowledge does not answer the question. The guard
  already runs, so this adds no model call.
  - Searching the unreadable collections to see whether they match was rejected: the notice would then tell the user
    that a collection they may not read holds something on their question.
  - Accepted cost: an answer the guard judges sufficient can still miss what an unreadable collection adds, and the user
    is no longer told.
  - Unchanged: a run that may read none of its collections says so, a collection the user references with `#` is always
    named when refused, and a profile with the guard off names what was left out on every answer.
- **Amended 2026-12-28 (documents read only in part):** figures and rows over an extracted table that include documents
  read only in part show a `partly_read_documents` warning (`PartlyReadDocuments` in `packages/agent`). Told only in the
  tool's result, Kimi-K2.6 left it out of 4 of 22 answers.
  - Asking the model in the tool's result to tell the user brought it into 23 of 23 answers, and was rejected: the
    warning would still depend on the model, against decision 2.
  - The notice names every such document of the table, at most ten and then how many more, not only those behind the
    figure: a missing row could have met any condition, and calls with other conditions in one answer then share one
    notice. It shows only when a counted row comes from such a document, so other questions stay without it.
  - A run another agent called is not told that the user saw the notice, since its notices stay on its own thread; the
    warning in the tool's result is then all that can reach the calling agent's user.
