# The Jira Agent Validates Model-Written JQL Alone and Refuses Oversized Selections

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
strict parse answer is matched by position and refused when malformed (`JiraMalformedAnswerError`), as is a ticket
outside the configured projects.

**2 — The model corrects its own query, within limits.** The model writes a `JqlReading` (condition and whether it was
copied from the user). Jira's reason goes back to the model, up to `max_query_attempts` (3). A version or project the
user named that does not exist ends the turn with `unknown_value` and the known versions; a correction may never drop or
swap a value the user named. Both are read from the condition before Jira is asked (`JiraUnknownValue`): its project
clauses against the permitted keys, its version clauses against the names and ids of the permitted projects' versions.
Jira's answer cannot decide it: it is worded in the account's language, so a correction shown "Der Wert '2.1' existiert
nicht" and the list of versions was free to answer about 2.0, and it accepts a version only a project outside the scope
has. Jira's English sentence stays as a second net for forms the condition reading misses. A condition marked as the
user's must appear in the message verbatim. The same holds for a ticket key the user named with its project prefix that
a `key`, `issue`, `issueKey` or `id` clause asks for: it is looked up (`GET issue`, decided by the status alone, 403 and
404 both meaning missing or not readable) before Jira validates the condition, and a missing one ends the turn with
`unknown_value`, because a correction rewrote `GHC-2646` into `2646` and could land on another existing ticket. Keys the
model added are left to Jira and the correction.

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
- **Disclosure.** The answer is told to say when the query selects more or less than asked and which word it read as
  another value, is given the counts by type and status, and ends with a fixed note when the request asks about fields
  the agent does not read (`JiraUnreadFields`).

**3 — Every ticket goes to the model whole, or the turn is refused.** The tickets are rendered into the leading system
message (`JiraTicketBlock`, tag-like text in tickets neutralised). `JiraTicketBudget` measures the fixed prompt and the
block against 85 % of the model's input window: a selection that does not fit is refused (`selection_too_large`, naming
the largest tickets), as is a single ticket that does not fit alone (`item_too_large`). The conversation history gives
way first (`NewestTurns`), never the tickets; an invariant checks the block is in the prompt sent. The answer is held to
`min(max_answer_tokens, the model's own limit)`; on a `length` stop it ends with a localised note that it is incomplete,
in the stream and the stored answer alike, and `LLMEvent.finish_reason` carries `length`.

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
here.

Rejected: a Jira-specific stop event, or a `RefusalStopEvent` subclass. The enum adds no tag to the WebSocket's
`DisplayEvents` union and no SDK type, and every existing `isinstance(…, RefusalStopEvent)` consumer keeps working.

## Consequences

- **Positive:** the projects and the fixed filter hold against any condition; an answer is complete, refused, or marked
  incomplete, never silently partial; callers branch on a reason instead of parsing text.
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
- **Operational:** the blueprint is renamed (`ReleaseNotesAgent` → `JiraAgent`, container `jira_agent`). Sysadmins grant
  it per tenant; old profiles show as offline and are not migrated.
- Amends `2026_09_28_capabilities_and_the_conversational_spine` (decisions 3 and 5) and, by note,
  `2026_06_04_self_awareness_as_explicit_per_agent_steps`.
