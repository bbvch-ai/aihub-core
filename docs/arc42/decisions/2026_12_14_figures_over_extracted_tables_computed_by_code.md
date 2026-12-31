# Figures over Extracted Tables Are Computed by Code, Not by the Model

## Context

`extract_records` (ADR `2026_10_26_whole_scope_extraction_and_tables_by_reference`) writes every row to a CSV file and
hands the model only the summary and about 1,500 characters of the first rows. Tables are kept out of the model on
purpose: given most of a table, models retype it.

That leaves no way for the model to get a count or a total right. On preprod, a Universal Agent was asked how many
pieces of one toner had been sold, in a 74-sheet workbook. It totalled the rows it could see and answered 18. The table
holds 47 rows and 552 pieces. The first fix gives the model the sum of every all-number column over all rows next to the
summary (`RecordsExtractedEvent.sums`, `ExtractionColumnSums`). It answers "how many in total" and nothing narrower:

- **Part of the rows.** "Without the Tonique", "only 400 ml" or "from 2025" needs a filter the summary cannot know in
  advance.
- **Per group.** "Per size", "per month" or "per currency" needs one figure per value. Adding amounts in different units
  or currencies is wrong, and the summary does not know which column holds the unit.
- **Follow-up questions.** After the table is shown, the next question is usually about that table. Today the model
  either extracts again (minutes, cost) or answers from the first rows (wrong).

Running pandas in the Code Interpreter sandbox works, but only where the profile and the user switched it on. It also
sends the table into a container the agent does not control, and makes the model write code for a question that is one
filter and one sum.

## Decision Drivers

- *Every figure comes from every row*: a figure the model works out from the rows it can see is wrong whenever the table
  is longer than its preview.
- *Deterministic*: the same question over the same table gives the same figure. Testable without a model.
- *No new infrastructure*, no sandbox, no copy of the rows in events or the thread.
- *The model states the figure; code computes it*: the model picks the filter, grouping and measure, which it does well,
  and never adds up numbers itself.

## Decision

1. **A tool over the stored table.** `aggregate_extracted_table` (`ExtractedTableTools`,
   `capabilities/record_extraction/`) reads the CSV `extract_records` stored, through core's
   `ExtractionFileStore.read_table` and `ExtractedTableCsv.decode`, which removes the marks added for spreadsheets. It
   returns a small markdown table:
   - **Measures:** `count`, `sum`, `min`, `max` and `average`, at most six.
   - **Grouping:** up to three `group_by` columns. Groups are sorted by the first measure, with a total row. Every group
     is listed while the result fits the profile's limit on a tool result, else a short list of the largest; the total
     also counts the groups not listed. Grouped by several columns, the result starts with the figures and the number of
     different values per single column (amendment 2026-12-28).
   - **Conditions:** `where` conditions that all must hold. Text conditions are `contains`, `equals`, `matches` (a
     regular expression) and their `not_` forms; `above`, `at_least`, `below` and `at_most` compare numbers, or dates
     when the value is one.
   - **Dates:** a cell holding only a date or period (`2025-07-01`, `28.01.2025`, `Juli 2025`) is read with core's
     `PeriodTextParser` and compared by day (`TableDate`). A cell without a date, one that can be read two ways
     (`03/04/2025`), or a period only partly past the bound is not decided: a row left out only for that is named in the
     result with what its cell holds, so the answer can say so. A bare year or `3.2025`, which read as a number too, is
     compared as most cells of the column read, so one stray number among dates hides no date and an exchange rate is
     never a month.
   - **Matching:** text compares ignoring case, accents and repeated spaces, so the spellings of one product in a
     document land in one group. `equals` compares two numbers by value, since a number field is stored as a float and a
     quantity of 2 reads `2.0`. Computation is `TableAggregation`, plain Python with no model involved.
   - **Patterns:** a `matches` pattern comes from the model, which a document's text can steer. It is compiled once, at
     most 500 characters, and searched on the `regex` engine within one two-second budget per call; the computation runs
     in a worker thread, so a pattern that backtracks without end fails the call instead of holding the agent.
2. **Numbers are read strictly.** A cell is a number only as Python writes one into the CSV (`15`, `-2.5`, `1e-05`). "12
   pcs" or "1'200" is text, never guessed at. Rows without a number are left out of a sum, and the result says how many
   were. The extraction schema already types number fields, so extracted quantities arrive as numbers.
3. **Only tables of this conversation.** `extract_tool_result_step` keeps each table it hands back in the thread
   (`ExtractedTables`, per profile, the newest five, each added in one step with core's `BaseContext.update`, a Valkey
   `WATCH`/`MULTI` transaction, since several extractions of one turn finish side by side and a plain read and write
   would lose one). The table is referenced as an id and a file, never as rows. The tool finds a table by id or file
   name, the newest by default, so a model cannot name a file of another thread. The bucket expires files after seven
   days; an expired table asks for a new extraction. Every member of a shared thread may compute over its tables, as
   each already sees their previews and downloads their files from the answer.
4. **What the figures cannot vouch for is said.** The result names a sample (five documents of a larger selection), rows
   marked unsure by the row condition, and rows from documents read only in part. The summary of a sample no longer
   gives sums, since they are not the selection's. A table is kept as a sample whenever it is one
   (`RecordsExtractedEvent.sample`), also above the profile's ceiling, where the sample awaits no confirmation. A field
   numbered apart from a column the table adds itself (`File 2` beside File) is found only by the name the table shows:
   its own name (`file`) fails the call, since it could mean either column.
5. **Offered where extraction is.** The tool is on when the profile's knowledge documents are. The extraction result
   points at it only when this run may call it (`ToolAvailability`: the blueprint declares it, the profile does not
   disable it), and then names the table's id. A kept table records the locale it was written in, since its Match and
   File columns are found by their localized headers on a later turn in another language. The Universal Agent offers it.
   `ToolLoop.run_function_step` now passes the run context to spec tools, whose store also reaches the thread.

## Consequences

**Positive**

- Counts and totals over part of a table, per group or per unit, are right whatever the table's length. A follow-up
  question costs one tool call instead of a new extraction.
- Figures are reproducible and unit-tested. An answer can be checked against the downloaded CSV with the same filter.
- No rows travel through events, the thread or the model.
- A model that can compute gets no ready-made sum (amendment 2026-12-23). The sums over all rows are handed to a model
  only when it has neither `aggregate_extracted_table` nor the code sandbox, with the note that they answer a question
  about every row and nothing narrower. Asked for the current contracts, a model had quoted the sum over all of them,
  expired ones and the old fee of an amended one included. The same figure came back from the tool when it was called
  without conditions, so its result now says that it covers every row whatever its kind or dates. The cost is one tool
  call for a total over the whole table.
- Amounts in different currencies or units are never added up (amendment 2026-12-18). `TableUnitColumns` recognises a
  column holding currencies or units by its name or its values (ISO codes, currency signs, common units), so a table
  handed back by another agent is covered too. Where the rows hold more than one, the aggregation groups by that column
  as well, its lines over all rows become one per currency or unit, and the column sums are split the same way; a count
  stays one figure. Each amount is split by its own unit column only (the one named after it, its name followed by
  nothing but a currency or unit word, else the one right after it, else all of them), so net, VAT and gross with a
  currency each, or an amount beside a quantity in kg, do not split each other, and "Total quantity unit" is never taken
  for the unit of "Total". Currency columns are told from unit columns: a price standing before its unit ("Preis,
  Einheit, Währung") is split by the currency as well, only an amount named as a quantity ("Menge", "Total quantity") is
  split by units alone, and an amount whose name states its currency ("Betrag CHF") is not split at all. Amounts asked
  together that each have a currency column of their own are given in a table each: grouped by all those columns at
  once, a VAT left without a currency split the net amounts in CHF into two lines the model had to add up. A column of
  currency signs alone (€, \$) is a currency column too. The spellings of one currency or unit count as one, in groups
  and in `equals` conditions: Swiss documents write CHF, Fr., SFr. and Franken side by side, and three totals of one
  currency, which the model may not add, would read to the user as three currencies; for that reason a group of them is
  named by its code (CHF), never as its first row writes it. This holds in currency and unit columns only: in any other
  the canton FR would read as CHF, and the departments HR and H as one. A cell of a column named for a currency that
  holds none ("CHF 5.00") is a group of its own, shown in brackets, instead of turning the split off for the whole
  table. A column named for a currency may write it out in full ("Schweizer Franken"), and Swiss abbreviations name a
  unit column (ME, Einh.). The schema prompt adds a currency field next to a money amount unless the request names one
  currency, since without that column no code can tell CHF from EUR. A model that computes the figures itself gets no
  sums, so it is told which columns hold the currencies or units and that no figure covers them all: the first rows it
  reads can all be in CHF, and code it wrote then added both currencies in a comparison of two half-years. A table of
  240 invoices in CHF and EUR was answered with one grand total adding both. The cost: a request for "amount in CHF"
  over documents partly in EUR gets no currency column, and that mix stays invisible to code.
- Totals per single column come with the groups of several (amendment 2026-12-28). Asked for the notice periods per
  supplier over 1,200 contracts, a model got every group right, then added up the totals per notice period itself and
  gave 1,300 contracts, or counted 13 suppliers instead of 12. The figures per value of each group column are therefore
  computed from the rows as well, so averages, minimums and maximums are right too, split by currency or unit like the
  groups; a count beside amounts is also given over all currencies. They stand before the groups, since the tool loop
  cuts a long result at its end, and where not all of them fit, a short list leaves its lines to the longer ones. The
  cost is a longer result: about 850 tokens instead of 600 for 12 suppliers and 5 notice periods. Totals per two of
  three columns still need a call of their own, and the result says so. Where groups are left out, the result names the
  conditions whose calls list them: told only that ten more groups exist, the model filled their cells of a supplier by
  period table with invented figures. What the answer must pass on (a sample, documents read only in part, several
  currencies) stands before the tables for the same reason: at the end, a long result lost it to the cut. The number of
  groups listed was first fixed at 50: with 60 groups, a model took the 50 listed for all of them and gave a supplier
  146 contracts instead of 152, though the total stood in the result, which had room for all 60. It now follows from
  `max_result_tokens` of the profile: every group is listed while they all fit, about 200 by two columns with the
  default limit. Where they do not, the totals per single column come first, the groups take a quarter of the limit at
  most, and the result says so before the list. Filling the limit instead was tried and dropped: from 198 of 225 groups,
  a model took the list for all of them and gave 37 of 45 suppliers a wrong total, while a short list made it ask for
  the others with the conditions the result names. The cost is five more calls for such a question. Two cases differ.
  Grouped by one column there are no totals to put first, so at least 50 groups are listed where they fit: with long
  names and five figures, a quarter held 19 of 400 vendors. And a column with almost a value per group, such as the
  file, gives way to the groups, since its list mostly repeats them: it had left room for 1 of 200 pairs of file and
  vendor. The conditions named are the values the cells hold, never the shortened name a group is shown by, each once
  whatever its spellings, and only while they are short. The lines for all rows cannot be left out as groups can, so
  their number is kept down: more than eight are written once, under the groups, instead of under every table, and rows
  with a remark in place of the currency share one line, which adds nothing up, once there are more than five different
  remarks. Three currencies by six units had taken 56 lines, and 150 remarks 10,900 tokens.

**Negative**

- The figures are only as good as the extraction: a row the model missed or misread is missing or wrong in every figure.
  The tool does not change that; it only stops the model from adding errors of its own.
- The model must still choose the right filter and grouping. A condition that matches nothing returns the column's
  spellings, so it can try again. Too wide a condition still counts rows it should not.
- A sum over a column of identifiers or unit prices is computed if asked, as is the sum of every all-number column a
  model without a tool to compute is given with the summary. Those sums are never shown to the user, since a sum of a
  year or an id column reads as a figure to a person. Telling additive columns apart would need the schema to mark them.
  That marking is left out until a wrong answer shows it is needed. Until then the extraction result tells the model a
  sum of a year or a number means nothing.
- Dates are compared by conditions only. `min` and `max` over a date column still find no number.

**Not done**

- No joins across tables, no arithmetic between columns (price × quantity) and no percentages. Those remain the
  sandbox's job where it is switched on.
