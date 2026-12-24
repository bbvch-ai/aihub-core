# The Jira Agent Validates Model-Written JQL Alone and Refuses Oversized Selections

> **Amended (2026-12-25).** A profile can also answer step by step, with tools. Decision 3 then does not apply; see
> `2026_12_25_jira_agent_answers_step_by_step_with_numbers_from_code`.

## Context

igs#28 generalises the Release Notes Agent (#1889) into one blueprint, the Jira Assistant (`JiraAgent`), whose profiles
answer a request from the live tickets of their Jira projects. Each profile holds a Jira connection, the projects it may
read, an optional fixed JQL filter, and two prompts: query instructions (turn the request into JQL) and response
instructions (answer from the tickets). It is used directly in chat, but mainly as a building block that the Universal
Agent delegates to or a flow calls.

A model now writes the JQL, so its condition is untrusted input. Two gaps on `main` made that unsafe or invisible:

- **Scope bypass.** `JiraJql.compose` only wrapped clauses in parentheses, and Jira validated only the combined query.
  The condition `issuetype = Bug) OR (labels = internal` closes the parenthesis itself: combined, it is valid JQL that
  reads every project the account sees and skips the admin's filter. Cloud's validation answer was also read leniently,
  so a missing result counted as valid.
- **Cut-off answers.** Nothing read `finish_reason`. An answer stopped by the output limit looked complete.

The answer must come from every selected ticket. Summarising tickets in batches, or dropping descriptions to fit, gives
release notes that silently miss changes.

## Decision Drivers

- *The scope cannot be widened by the model or the user*: the projects and the fixed filter apply to every query.
- *Nothing clipped*: the answer reads every selected ticket whole, or the turn is refused.
- *A caller can act on the outcome*: "no tickets match" and "Jira is down" are different events, not just different
  sentences.
- *Jira's text never reaches the chat*: it can name values from any project the account sees.

## Decision

**1 — Each clause is validated alone, then combined.** `JiraSearchSession.check([filter, condition])` strips each
clause, checks its structure locally (`JiraJql.structure_problems`: balanced parentheses and closed strings outside
quotes, no `ORDER BY`), asks Jira about each non-empty clause on its own, and then about the composed query.
`JiraInvalidQueryError.clause_index` names the first failing clause, `None` when only the combination fails, so the
agent tells a broken admin filter (a configuration problem) from a broken condition (corrected by the model). Cloud's
strict parse answer is refused when malformed (`JiraMalformedAnswerError`), as is a ticket outside the configured
projects. *Amended 2026-12-22 (PR #2793 review):* Cloud is asked one query per parse request, as Data Center is, since
Jira documents neither the order of the results nor an unchanged echoed query; a differing echo still only warns, since
raising would refuse every valid query of a form Jira normalises. It costs one more request per answer when a fixed
filter is set.

**2 — The model corrects its own query, within limits.** The model writes a `JqlReading` (condition and whether it was
copied from the user). Jira's reason goes back to the model, up to `max_query_attempts` (3). A version or project the
user named that does not exist ends the turn with `unknown_value` and the known versions; a correction may never drop or
swap a value the user named. Both are read from the condition before Jira is asked (`JiraUnknownValue`): its project
clauses against the permitted keys, its version clauses against the names and ids of the permitted projects' versions.
Jira's answer cannot decide it: it is worded in the account's language, so a correction shown "Der Wert '2.1' existiert
nicht" and the list of versions was free to answer about 2.0, and it accepts a version only a project outside the scope
has. Jira's English sentence stays as a second net for forms the condition reading misses. *Amended 2026-12-22 (PR #2793
review):* a version counts as the user's when the request contains it, except where it lies only inside a longer version
of the permitted projects written whole, with an optional `v` ("1.0" in "1.0.3"), which is the model's slip and is
corrected; inside a longer version that does not exist ("1.0.30", "0.327-rc1") it still counts, since a correction could
swap it. A token boundary was rejected: it no longer finds "v2.12" or "aihub-0.326". Projects keep the substring test,
since a word boundary misses "Kundenportal" for Portal. A version the model selects tickets by that the permitted
projects do not have is sent back after Jira accepted the condition, which it does when a project outside the scope has
that version, and when the model keeps writing it the turn ends as `unknown_value` with the known versions, since "no
query Jira accepts" would be untrue. One a clause excludes goes to Jira as written, as negated project clauses do: told
to correct it, the model could only exclude a real version, which hides its tickets; a user-named one still ends the
turn. A version Jira rejects is still corrected with Jira's own words. A condition marked as the user's must appear in
the message verbatim; an empty one counts as the model's, since it is in every message (PR #2793 review).

A ticket key the user named is handled the same way, when it carries its project prefix and a `key`, `issue`, `issueKey`
or `id` clause asks for it: it is looked up (`GET issue`, decided by the status alone, 403 and 404 both meaning missing
or not readable) before Jira validates the condition, and a missing one ends the turn with `unknown_value`, because a
correction rewrote `GHC-2646` into `2646` and could land on another existing ticket. Keys the model added are left to
Jira and the correction. The first missing key in the condition's order ends the turn; keys are asked five at a time,
asking stops at the first group with a missing one, and answers are cached for the session (PR #2793 review: 150 pasted
keys cost 150 sequential requests on every attempt).

*Amended 2026-12-21 (igs#28 Major fixes): projects, issue types and rejected clauses.* "Never drop or swap a value the
user named" now holds for versions and ticket keys only; the rest is narrowed as follows.

- **Project words.** The session carries each project's Jira name and issue types (`JiraProject`, from the visibility
  check, no extra request). A project value whose words (`[a-z0-9]+` after casefold) appear in order in a permitted
  project's key and name ("aihub-core" for GHC "GitHub aihub-core (import)") is that project. Its clause is corrected
  once, for all its values, to `project in (<keys>)`, or written without when the keys are every permitted project; a
  negated clause becomes `project not in (<keys>)` and is never dropped. Jira's own "does not exist" for such a word
  gets the same correction instead of ending the turn. Any other project the user named in a positive clause still ends
  the turn with `unknown_value`, now saying the assistant "does not know" it as one of its projects, with their names;
  an unknown value in a negated clause is left to Jira.
- **Requests naming some projects.** When a profile reads several projects and the request names some of them (keys
  written as whole words outside ticket keys, less those the condition excludes, plus the projects its words were read
  as), the condition must hold exactly one top-level `project in (…)` with a non-empty subset of them, joined by AND,
  with no top-level OR and no other project clause (`JiraUnknownValue.restricts_to`). Otherwise the model is told to
  restrict it. A word the model keeps writing, or a restriction it never makes, ends the turn with `invalid_query`.
- **Issue types and rejected clauses.** The query model reads the issue types each project lists. A rejected value in an
  issue-type clause may be replaced with a listed type or the clause removed; in a status, label or component clause the
  clause may only be removed. A version or ticket-key clause is never removed.
- **Disclosure.** *Amended again 2026-12-21 (fix round).* What the agent knows the corrections did, it says itself:
  asked to, the answer model disclosed it in none of 93 turns. `JiraUnknownValue.rejected_values` reads Jira's English
  "does not exist" sentences for every field but versions, projects and ticket keys, and the values of a clause whose
  field Jira does not know; the writer keeps the values the user named (`JiraRejectedValue.named_in`). On acceptance,
  each becomes a `JiraQueryNote` on `JiraQueryWrittenEvent`, the first that applies: no note while the condition still
  selects by the value; read as a project, when the value is a word of a permitted project's name; exclusion dropped;
  replaced; narrowed; moved to a text search; clause dropped; field unknown, when its value has gone. Every project word
  read adds a note, and `JiraIssueTypeReading` adds one for issue types the condition selects that the request does not
  name ("features and enhancements" read as Story and Epic). Each note is a fixed sentence in the user's language after
  the answer, and after the refusals about what the query selected (`no_matches`, `too_many_results`,
  `selection_too_large`); every other refusal is unchanged. Every sentence says how the query selected, never what the
  tickets are. The answer prompt states the same notes as facts, in English, and still asks the model to say what only
  it can see, such as a status word or a date read as something else. When the condition selects two or more fix
  versions the tickets carry, the ticket block is grouped by fix version, then type, so a comparison places each ticket
  under its own release and type. The counts by type and status, and the note for a request about fields the agent does
  not read (`JiraUnreadFields`), stay. *Amended 2026-12-22 (notices):* the notes, the incomplete note and the
  unread-fields note are no longer sentences after the answer or the refusal but notices beside it (`JiraNotices`, kinds
  `query_reading`, `answer_cut_short`, `fields_not_read`), as ADR `2026_12_18_notices_shown_apart_from_the_answer`
  requires; a note is a warning when the query selects other tickets than the words asked for. The stored and streamed
  answer is the model's text, or the refusal sentence. A copy of the sentences stays on the stop event
  (`LLMStopEvent.notes`, `RefusalStopEvent.notes`), which a calling agent reads after the answer and no client shows. A
  JSON-schema caller now gets the notices too. As a deliberate exception to decision 2 of that ADR, the answer prompt
  does not say the user already sees the notes: it states them as facts, word for word as before, since rewording the
  neighbouring disclosure sentence made the model leave tickets out of long release notes (measured, 3.7 against 0.7 of
  55), so the Jira prompts stay as they were; the wording of the facts sentence itself was not measured.

**3 — Every ticket goes to the model whole, or the turn is refused.** The tickets are rendered into the leading system
message (`JiraTicketBlock`, tag-like text in tickets neutralised). `JiraTicketBudget` measures the fixed prompt and the
block against 85 % of the model's input window: a selection that does not fit is refused (`selection_too_large`, naming
the largest tickets), as is a single ticket that does not fit alone (`item_too_large`). The conversation history gives
way first (`NewestTurns`), never the tickets; an invariant checks the block is in the prompt sent. The answer is held to
`min(max_answer_tokens, the model's own limit)`; on a `length` stop a localised notice says it is incomplete (amended
2026-12-22: beside the answer, no longer in it; never on a JSON answer, which is whole, refused, or written by the
correction, see 5; a plain answer with no text at the limit is refused as `selection_too_large`
(`answer_cut_short_empty`), since a blank reply would look like a successful one), and `LLMEvent.finish_reason` carries
`length`.

**4 — No meta-question gate (D15).** `contextualize_step` calls `Conversation.contextualize(history)` without the
message. Every message is a request about tickets: with the gate, "What changed in 2.0?" read as a question about the
assistant. The capability's code is unchanged; a call without a message already skipped inspection.

**5 — Every non-answer is a `RefusalStopEvent` with a reason (D20).** New, generically named `RefusalReason` members
(`invalid_configuration`, `access_denied`, `invalid_query`, `unknown_value`, `source_answer_malformed`,
`source_unavailable`, `no_matches`, `too_many_results`, `selection_too_large`, `item_too_large`) cover the outcomes. The
sentence is streamed and stored as the answer; Jira's text goes to the log only. Passed to
`Conversation.complete(answer, stop)`, a refusal reaches a JSON-schema caller unchanged. `AgentTools` hands a refusal
with text back to the calling model as `{"reason": …, "answer": …}`, for every blueprint, so the model can act on it.
The OpenAI-compatible API carries neither the reason nor `finish_reason = "length"`; that gap is documented, not closed
here. *Amended 2026-12-22 (PR #2793 review):* with a response schema, an answer the output limit cut short with text
that does not validate against the schema is refused as `selection_too_large` (`json_cut_short`), after the partial JSON
already streamed, and is never handed to the schema correction: asked only to make the JSON valid, it could close it
early with tickets left out, and the API sends the validated JSON with `finish_reason: "stop"`. JSON that validates,
only padded with blank space up to the limit, is handed on as the answer. An answer with no text (the limit spent on
thinking) still goes to the correction, which runs with thinking off; without a schema, such an answer is refused as
`selection_too_large` too (`answer_cut_short_empty`, amended in PR #2799's review), with its query notes beside the
sentence. With notices, the refusal's query notes are shown beside its sentence as on any noted refusal, and no
`answer_cut_short` notice is shown for a JSON answer: the one handed on is whole, or comes from the correction.

Rejected: a Jira-specific stop event, or a `RefusalStopEvent` subclass. The enum adds no tag to the WebSocket's
`DisplayEvents` union and no SDK type, and every existing `isinstance(…, RefusalStopEvent)` consumer keeps working.

## Consequences

- **Positive:** the projects and the fixed filter hold against any condition; an answer the output limit cuts off is
  refused or marked incomplete, never silently partial (the model may still leave tickets out, see below); callers
  branch on a reason instead of parsing text.
- **Negative:** a request larger than the model's window or output limit is refused or cut off rather than answered in
  parts; batching is a follow-up. Each check costs one Jira round trip per clause plus one for the combination (cached
  per session for accepted clauses).
- **Negative:** a version the condition names in a form the reading does not parse (`was`, `changed`) is caught only by
  Jira's English sentence; on an account in another language it goes back to the model like any other problem.
- **Negative (amendment 2026-12-21):** generic name words ("github", "import") match every project that has them, which
  never selects outside the permitted projects. A product word in neither the Jira name nor the query instructions is
  refused; admins name the product in the query instructions. A key that is also an everyday word ("API") can trigger
  the restriction in a profile with several projects. A removed status, label or component clause widens the selection,
  which the answer discloses and which can lead to more size refusals. The unread-fields note also follows feature names
  such as "reporter dashboard".
- **Negative (fix round 2026-12-21):** the notes read Jira's English sentences; on an account in another language no
  note is made and the answer relies on the prompt alone, so the docs advise an English account. A caller asking for a
  JSON response schema gets no sentence, which would break the JSON, only the facts in the prompt (an answer cut off
  with a schema is refused, see 5); notes on the stop event are a follow-up (done 2026-12-22, see the next bullet).
  Everyday "task" and "story" count as naming those types, so no sentence follows for them. A value the user named now
  reaches the chat in a fixed localized sentence, next to the field Jira named; Jira's own text still does not.
- **Negative (notices 2026-12-22):** a client that reads only the answer text no longer sees the notes: a plain OpenAI
  client ignoring `aihub_notices` (scripts, n8n), the process engine reading `output_messages` (the notes are in
  `agent_stop_event.notes`), and the thread history. A Universal Agent user sees no card for a tool-called Jira
  Assistant, whose notices stay on its own thread; the calling model gets the notes, labelled as not yet shown to its
  user, and forwarding the notices themselves is a follow-up. A delegating model that asked for JSON gets the JSON
  alone. A next turn's answer model no longer reads the earlier turn's notes, since clients send back the text they
  showed.
- **Negative (2026-12-22):** the agent gives the model every ticket the query selects but does not check that the answer
  names each one: in release notes for 55 tickets with `gemma-4-31B-it`, 14 of 30 answers through the agent left out 1
  to 4 tickets without saying so, and 27 of 30 with the same prompt sent directly to the model left out 1 to 5. The Jira
  page documents the limit; a replay indicates a limit of the model, since the same few tickets are left out again and
  again, and their order in the prompt and one label changed how often.
- **Operational:** the blueprint is renamed (`ReleaseNotesAgent` → `JiraAgent`, container `jira_agent`). Sysadmins grant
  it per tenant; old profiles show as offline and are not migrated.
- Amends `2026_09_28_capabilities_and_the_conversational_spine` (decisions 3 and 5) and, by note,
  `2026_06_04_self_awareness_as_explicit_per_agent_steps`.
