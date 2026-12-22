# Profile Columns Lead Every Table

## Context

Since the change to unattended extraction, a Data Extraction profile bounds where a table is read from (collections,
path glob, document types, ADR `2026_12_17_profile_document_types_bound_table_extraction`), and everything else comes
from the request. Reviewing the profile form, the product owner found that a profile made for one purpose (invoices,
contracts, SLAs) still had no way to fix what its table holds: the columns came from each request, or from free-text
instructions a model may read differently each time. The period and the conditions were judged to belong to each
request, so only the columns need a field.

## Decision Drivers

- *A profile's purpose is visible and stable*: an admin fills in a field, not prompt text.
- *Recurring and delegated runs get the same table shape*, whoever words the request.
- *A request stays flexible*: it can still ask for more values.

## Decision

- `RecordExtractionConfig.columns`, optional, is offered only on the Knowledge Extraction Agent's form. Empty keeps
  today's behaviour.
- The profile's columns come first in every table; the columns a request names follow, a repeated one listed once. A
  request can add columns, never drop one, and a request naming none gets the profile's. The merge is code
  (`ExtractionRequestPlainAnswer.with_profile_columns`), after the reading and again after a form answer, so neither a
  model nor a form edit can drop one.
- The reading step is told the profile's columns, so it writes only the further columns the request asks for. Both the
  agent's own reading and `extract_records` pass through it.
- The request as understood names the profile's columns on their own line.
- Period, document and row conditions get no profile fields: they come from each request. The Instructions help text
  says so.

## Consequences

- Tables of one profile share their first columns across runs, which a calling agent or a later scheduled run can rely
  on.
- A request asking for fewer columns still gets all of the profile's.
- Column names are compared as written (case-insensitive); a reworded duplicate ("invoice no." next to "invoice number")
  stays a second column. The reading prompt keeps this rare.
