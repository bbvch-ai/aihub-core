# Sandbox Approvals Last the Conversation, at the User's Choice

## Context

The Universal Agent works in the user's code sandbox through four tools that change something: `run_command`,
`send_process_input`, `write_file` and `replace_file_content`. Since #2260 each of them asks for approval on every call,
because a document the model reads can ask for them: in testing, a README inside an attached zip that asked for a script
to be run was followed, although the agent's instructions forbid it.

Asking on every call made ordinary work tiring. A question about a spreadsheet such as Billing.xlsx usually takes a
script written to a file, a command that runs it and a second command after a fix: three dialogs for one answer, each
showing raw code. An admin could relax this per tool, but only profile by profile and for every user of the profile, and
*Never* removes consent altogether. A profile could already set *once per conversation*, but then the first approval
covered only that one tool, and the user could not tell from the dialog how long it would last.

## Decision Drivers

- *One dialog per conversation for ordinary work*, not one per call.
- *The user decides how long an approval lasts*, in the dialog, within what the admin's profile allows.
- *No approval wider than the user was told*: what the dialog names is exactly what is remembered.
- *A narrower approval never unlocks a broader tool*: allowing a file change must not let a new command run.
- *The model's words decide nothing*: an assistant's description of a call can be written by a document it read.
- *Admins keep the last word*: a profile rule still overrides the default, and *Ask for every call* stays a plain
  yes/no.

## Decision

1. **New default.** The four tools ask **once per conversation** (`ToolApprovalPolicy.ONCE_PER_THREAD`), remembered per
   user in the thread context, as other once-per-conversation tools already are. A profile rule still wins.
2. **The user chooses in the dialog.** A request whose policy is once per answer or once per conversation carries
   `choices` (`ToolApprovalChoice`: *Allow only this call*, *Allow for the rest of this answer/conversation*), and the
   answer carries `remember`. The loop remembers only when `remember` is true **and** the stored request offered a
   remembering choice, so a plain yes from a client that shows no choices approves the call only. The OpenWebUI pipe
   shows the choices as a select in OpenWebUI's input dialog, which uses the same capped modal as the yes/no
   confirmation. *Allow only this call* is preselected: the select has the keyboard focus when the dialog opens and
   Enter confirms it, so with the lasting choice preselected a user typing their next message allowed commands for the
   whole conversation unread. Requests asked on every call stay a plain yes/no.
3. **One-way coverage.** `ToolOptions.approval_covers` lists the tools a remembered approval also lets through:
   `run_command` covers `send_process_input`, `write_file` and `replace_file_content`; `send_process_input` covers the
   two file tools; each file tool covers the other. Nothing covers `run_command`, since a command can do everything the
   others can, but not the other way round. A covered tool is remembered only when the run may use it and its own policy
   lets an approval last as long as the one that covers it, and then for that long: with file writes set to once per
   answer, a command allowed for the conversation does not cover them, since the next answer would ask again. The dialog
   names exactly those tools (`ToolApprovalCoverage` is the one source for both) on a line of its own above the select
   (`ToolApprovalRequestEvent.covers`), because a closed select cuts a long choice off. Declines stay per tool.
4. **The assistant's note, untrusted.** The four tools take an optional `purpose` argument
   (`ToolOptions.purpose_argument`). The dialog keeps showing the raw command, or for writes and edits the file path,
   and adds the purpose as one escaped line, at most 300 characters, labelled *Assistant's note*, which scrolls after
   three lines so that the dialog, which cannot scroll, keeps its buttons on a 600 px high screen; the status line shows
   it as "— the assistant says: …" (`ToolEvent.purpose`). It never reaches the policy, the approval check or the
   choices. Without it, the dialog looks as before.
5. **OpenWebUI's question card is not used.** `request:user_input` renders its own card outside the capped modal, has a
   timeout of its own, and offers free text, which an approval must not accept.

## Consequences

**Positive**

- A typical spreadsheet question asks once instead of three times, and the user sees in the dialog how long the approval
  lasts and what else it covers.
- Admins who want every call confirmed set *Ask for every call* per tool; nothing else changes for them.
- The change is in the tool loop, so every once-per-answer or once-per-conversation tool of any agent offers the same
  choice.

**Negative**

- **Accepted risk.** Once a user allows commands for a conversation, an instruction hidden in a file or page the agent
  reads later in that conversation can run commands in that user's own sandbox home without asking. Such commands can
  change or delete the user's sandbox files, and leave instructions behind that later conversations read; an operator
  can restore only part of that. All users share one sandbox container, each confined to their own home. The ticket
  author accepted this risk; users handling untrusted files should choose *Allow only this call*.
- The dialog takes the keyboard focus, so an Enter meant for the chat box while it opens allows that one call unread.
  The next call asks again. Preselecting nothing would avoid this, at the cost of one more step in every approval.
- Write and edit dialogs show only the file's path, not its content.
- The purpose is written by the model. It is labelled as the assistant's and escaped, but the label does not say that
  nobody checked it, and a misleading note can still make a user approve a call they would otherwise read more closely;
  the raw command stays beside it for that reason.
- Pipe, API and agents must ship together: an older pipe approves the call only, and an older agent asks a plain yes/no.
- Further egress and output-channel hardening is tracked separately.

**Rejected**

- *Never* as the default for the four tools: no consent at all.
- A saved per-user setting ("always allow commands"): it outlives the conversation the user was looking at when they
  chose it.
- A classifier that skips the dialog for commands it judges safe: a model that decides from what it reads can be steered
  by what it reads. Checks may at most re-ask after a conversation-wide approval, which is measured separately first.
