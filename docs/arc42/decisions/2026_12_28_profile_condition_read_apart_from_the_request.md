# Profile Condition Read Apart from the Request

## Context

A Data Extraction profile's instruction prompt can hold a condition for every request, such as *only invoices from
Globex Systems AG* (ADR `2026_12_18_profile_instruction_section_reads_one_type`). One model call read the prompt
together with the chat message, and the prompt asked it to list both conditions. For *all invoices from Initech
Solutions*, Kimi-K2.6 dropped the profile's supplier in every run and the other supplier's invoices were read;
Gemma-4-31B kept both. Since the "request as understood" shows that same reading, nothing told the user
(aihub-core-private#609).

## Decision Drivers

- *A chat message narrows what the profile sets, never widens it*, whichever model reads it.
- *The profile's condition is visible* in every answer, so a misreading of it can be seen.
- *An empty table must not read as "there are no such documents"* when the profile is the reason.
- *A request that fits within the profile is never refused.*

## Decision

- The instruction prompt is read by a call of its own (`ProfileInstructionReading`), which never sees the chat message
  and runs at the same time as the request's. The request's reading still sees the prompt for its guidance on names,
  folders and values, and is told not to copy its conditions.
- Code joins the two: recorded values all have to hold, a requested type counts only when the profile's types allow it,
  and conditions in words are joined into one sentence saying that both must hold. The profile's condition is left out
  of the schema the request's model fills, so that model cannot change it.
- A request that contradicts it reads nothing, and the answer names both sides. The request's model names the other
  supplier, party, number or status, and code keeps that only when it stands in the user's own words: models also called
  *all contracts* a contradiction. *Amended 2027-01-01:* a kind of document (*only hosting agreements*) is such a
  condition too, and code keeps a conflict only when the profile limits what it names. See ADR
  `2027_01_01_kind_of_document_judged_in_a_call_of_its_own`.
- The answer, the request form and the discovery loop state the condition on a line of its own. Dropping the document
  condition in the form drops the request's, not the profile's.
- Instructions that cannot be read stop the request instead of reading documents without their condition.

## Consequences

- Each request of a profile with an instruction prompt, which includes the default one, costs one more short model call.
- A contradiction the model misses still reads nothing outside the profile: both conditions apply, so the table is empty
  or short, and the line naming the profile's condition explains it.
- The prompt is still read by a model. Collections, path filter, document type and the user's access stay the boundaries
  code enforces, and are the ones to use for what a profile must never read.
- A period in the instruction prompt is judged on each document instead of matched against the paths. The period belongs
  to each request.
- `extract_records` called by a model has no profile instructions and is unchanged.
