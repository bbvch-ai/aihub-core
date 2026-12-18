# Table Extraction Asks Back Only Where the Profile Says

## Context

The Knowledge Extraction Agent and the Universal Agent's `extract_records` asked every new table request back in a
request form, and asked again with a sample when more than 100 documents matched (ADR
`2026_10_26_whole_scope_extraction_and_tables_by_reference`). A run nobody watches cannot answer: when another agent
asks the extraction agent as a tool, the dispatcher fails the run as soon as it asks, and a later scheduled run would
have no one to answer either. A customer asked for an agent that collects data from many files without asking back
(bbvch-ai/aihub-core-private#573).

## Decision Drivers

- *Callable by other agents and, later, unattended*: no step may wait for a person by default.
- *Reliability without a person*: a misread request must still be visible, and a broad request must not read far too
  many documents.
- *Keep the form where it helps*: a profile that wants a person to check the reading before any document is read can
  keep it.

## Decision

- `RecordExtractionConfig.confirm_request`, off by default, turns the request forms and the sample on. A run called as a
  tool never asks, whatever the switch says.
- A run that does not ask reads every matching document up to `max_documents_total`. Above it nothing is read: the
  answer gives the exact number of matches, the request as read and how the matches break down by folder, year, type and
  collection, so the request can be narrowed. The ceiling is the only bound on cost in this mode.
- The Knowledge Extraction Agent states the request as understood above the table and in the follow-ups' summary, so a
  misreading shows and a follow-up message corrects it.

## Consequences

- Existing profiles stop asking after the upgrade, unless an admin switches **Confirm the Request Before Reading** on.
- A misread column or condition no longer shows in a sample before the full run; the request as understood in the answer
  is the remaining check.
- The Universal Agent can ask the extraction agent as a tool and get a table instead of an error.
- Taking the criteria from the request through one shared reading step for `extract_records`, and the profile's document
  types as part of its boundary, are follow-up steps of #573.
