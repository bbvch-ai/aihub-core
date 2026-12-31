# One Row Is What the Request Asks For

## Context

Table extraction designs its columns from the values a request names, and the columns were also meant to decide what a
row is (ADR `2026_10_26_whole_scope_extraction_and_tables_by_reference`). With general names they do not. "Number, date
and amount of all invoices" reached the column design as "number, date and amount": the word "invoices" had been used to
select the documents and was dropped. Line items, tax lines and subtotals also have an amount, so an invoice came back
as several rows, and a sum over the table counted it more than once.

## Decision Drivers

- *Totals can be trusted*: one invoice counts once.
- *Users write general column names*, and a calling agent passes on their words.
- *Requests for line items keep working.*

## Decision

- The model that reads the request also states what one row stands for (`record_kind`), or nothing when the request
  leaves it open.
- It is kept on the event and on `RecordSchema`, so every document, every window and a confirmed sample use the same
  one.
- Both prompts are told it. For a whole document they ask for one record holding the value of the whole; for a part, for
  every single part. Without it, the prompts are the same as before.
- A question about one product or service ("what did hosting cost on the 2025 invoices") is about its line items: a row
  is the line item, never the invoice, whose total would look like a plausible but wrong answer. Lines that only work
  out an item's price belong to that item.
- Where instructions decide which rows to keep, the model may also mark a row "no", and code drops it. Some models copy
  a whole table instead of leaving rows out, and without that mark they could only call the others "unsure".
- The answer names it under the request as understood, so a wrong reading is visible.

Alternatives considered:

- *Merging rows of one document afterwards*: code cannot tell a line item from a second invoice in the same file.
- *Asking for clearer column names in the documentation only*: users of a calling agent never see that advice.
- *Fixing it by document type*: helps only profiles with a type, and would break requests for line items.

## Consequences

- The result depends on a model reading the request correctly; it is a statement to the model, not a rule in code.
- An amount that a document states only for its parts stays empty instead of being taken from one of them.
- How detailed line items are where a document groups them still varies between runs.
