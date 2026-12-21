# The Content of an Extracted Table Is Read in Pages, Within One Answer's Budget

## Context

`aggregate_extracted_table` (ADR `2026_12_14_figures_over_extracted_tables_computed_by_code`) answers counts and totals
over every row of an extracted table. Questions about what the rows say still reach the model through the table's first
rows only, about 1,500 characters: "summarise the notice periods per supplier", "which contracts differ from the others
in their liability clause". On a table of a few hundred rows the answer describes the first rows as if they were the
whole table, and nothing tells the user so.

Code cannot answer these questions: whether a clause differs from the others in meaning is the model's judgement. The
model has to read the rows. Two limits stand in the way:

- **One tool result** is cut at the profile's `max_result_tokens` (4,000 by default), mid-row if need be.
- **One answer's prompt** is condensed by the tool loop once the conversation outgrows `input_budget`: earlier results
  are summarised in place. Rows read early would then reach the answer as a summary, and the answer could no longer say
  which rows it covered.

## Decision Drivers

- *No row left out unnoticed*: an answer covers every row, or says how many it did not cover.
- *The model judges, code counts*: the model reads and compares rows; the tool decides which rows a page holds, how many
  were read and how many are left.
- *Works without the code sandbox*: Code Interpreter is off for many profiles and users.
- *No new kind of model call*: no summarising model inside the tool.

## Decision

1. **A row reader next to the aggregation.** `read_extracted_table_rows` (`ExtractedTableTools`) reads a table kept in
   the thread, the newest or one named by id or file name, and returns one page as CSV: a `row` column with each row's
   number in the stored table, then only the columns asked for (every column when none are), only the rows meeting the
   same conditions the aggregation takes. Each page states the rows it holds ("rows 41 to 80 of 212") and the
   `first_row` of the next page, or that every row is read, followed by the notes the aggregation passes on (sample,
   unsure rows, partly read documents), all before the CSV, so a cut of the result could never take them. `first_row` counts positions among the rows meeting the conditions, while the
   `row` column numbers rows in the whole table; under conditions a page names both ("matching rows 1 to 40 of 57 …
   (rows 3 to 183 in the row column)"), so the model goes on by position. A page also names the `first_row` of up to
   `PAGES_AHEAD` (5) following pages that fit what the answer has left (`TablePage.starts`), and asks for them side by
   side in one round: read one page per decision, a profile's ten decisions covered 1,167 of 1,200 rows.
2. **A page fits one result.** A page holds rows up to `PAGE_SHARE_OF_RESULT` (0.75) of `max_result_tokens`, counted
   with the tokenizer the loop caps a result with (`TablePage.fitted`): CSV of short numbers and dates takes a token
   about every two characters, so a page sized at four characters a token went past the cap, and the cut took its last
   rows and the line saying where to go on. A row longer than a page is shown alone with its cells shortened until the written CSV line
   fits, quoting included, so reading always moves on.
3. **An answer reads within a budget.** One run reads at most `TURN_SHARE_OF_INPUT` (0.5) of `input_budget` tokens of
   table rows (`TableReadingBudget`), counted in the run context in one step, because the pages of one round are read
   side by side. Past it the tool returns no rows: it names the rows of the page it could not read and tells the model
   to answer only for the pages it received, to say which rows are not read and to offer going on in the next message,
   where a new run has a budget of its own. It names only that page's rows and no count of rows read, since the budget
   may have gone to another table or to pages read side by side, and a page further on may have been read in the same
   round.
4. **Rows go only to the table's owner.** The row reader, the aggregation and the sandbox read a table only for the user
   it was extracted for (`ExtractionFileStore.owned_by`), as its download link does. A conversation can be shared: in a
   Teams channel every member asks in one thread, and another member keeps the counts and first rows everyone was
   shown, but not every row of a table built from documents only its owner may read. A run without a user reads its
   tables, which are stored without an owner.
5. **Each tool is offered on its own.** `AggregatableTables.keep` keeps a table where the run may call either tool and
   returns the ones it may call; `RecordsToolResult` points the model at exactly those, so a profile that disables the
   aggregation can still read rows, and the other way round.
6. **The whole table in the code sandbox.** While Code Interpreter is on, the sandbox's `run_command` counts as a tool
   for the table, so a table is kept even where both table tools are disabled, and the result names the CSV file.
   `SandboxWorkspace.prepare`, which every sandbox call runs, places each kept table of the conversation in the
   conversation's folder beside the attached files: the stored CSV, unchanged, once per table, recorded under
   `extracted-table:{id}` so a file the code deleted or changed is never put back. The file is named after the download
   with the end of the extraction id appended (`SandboxWorkspace.table_filename`), the name the tool result gives:
   tables of one day share a download name, and a taken name would be placed as `name (2)`. Only tables not placed yet
   are looked up in storage, so a sandbox call with nothing new to place does not depend on it. A table extracted on a
   turn with Code Interpreter off is placed once a later turn switches it on, but only if it was kept: a table extracted
   while both table tools were disabled and Code Interpreter was off is kept nowhere, so a later turn cannot reach it. A
   table that expired from storage is left out instead of failing the call. Code covers what neither tool computes: a
   chart, a computed column, a join with an attached file.

## Consequences

- Summaries, comparisons and groupings by meaning cover every row of a table that fits one answer's budget, and a
  follow-up question reads the same table without extracting again.
- A table larger than the budget is answered in parts, and every part says how many rows are left. With the default
  limits, a page holds about 12,000 characters: 250 rows of a supplier and a notice period fit one page, while all
  columns of the same table may take several.
- The model reads rows it must not retype. The tool and the prompt tell it so; whether it complies is checked by hand,
  as with the first rows of a table.
- Reading costs prompt tokens: a full budget is half the input window, every round of the loop.
- The aggregation's result names the conditions it counted, each value cut at 100 characters and all of them at 400:
  given nine counts that said only "123 meet the conditions", a model put six of them against the wrong topic. The
  tool asks for one call per condition, side by side, when several are counted.
- The rows reach the model's provider like any tool result. Nothing new leaves the platform: the same rows were already
  extracted by a model.
- Row cells are document text, so an instruction written into a document reaches the model the way the first rows of a
  table already did, only in every row rather than about 1,500 characters. No tool reachable from the rows is new.
- The sandbox copy is the user's own: they can see and change it in their sandbox home, and it stays there after the
  stored table expires, like an attached file.
- Every page reads the stored CSV again and filters it whole. That is cheap at the sizes extracted today; a short-lived
  cache per run would be the place to start if tables grow large.
