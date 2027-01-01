---
title: Knowledge Extraction Agent
description: Collects records from many knowledge documents into one table, such as every hardware position on a supplier's 2025 invoices, each row naming the file it came from.
---

# Knowledge Extraction Agent

The **Knowledge Extraction Agent** answers requests that need every matching line from many documents, not the few most
similar passages a knowledge search returns. A user asks in one chat message, for example *"Find all billing positions
regarding hardware on the 2025 bills from Acme"*, and gets back one table: one row per record found, each row naming the
path and file it came from, with a summary of how many files were read, how many rows were found and which files could
not be read. The whole table is also a CSV file to download.

::: tip When to reach for this agent
Use it when the answer is a list of records collected across documents: invoice lines, contract parties, service levels,
deadlines. For a question one passage answers, the
[Document Intelligence Assistant](../5_document_intelligence_assistant/) is faster and cites its sources. The
[Universal Agent](../13_universal_agent/) offers the same extraction as one of its tools when its profile switches the
document tools on, with the same request form before it extracts where its profile asks for one.
:::

## What it does

```mermaid
flowchart LR
    A[User message] --> B[Read the request]
    B --> C[User confirms in the form,<br/>where the profile asks]
    C --> D[Every document<br/>in scope]
    D --> E[Design the columns]
    E --> F[Extract from every<br/>document in parallel]
    F --> G[Table preview,<br/>summary and CSV]
```

1. **Read the request.** One model call reads the message: the columns the user asks for, which documents count (the
   document condition), which rows to keep, any folder or file the user names, the period that dates the wanted
   documents, and any calculation asked for. A follow-up such as *"the same for 2024"* is read with the conversation.
2. **Confirm the request, where the profile asks.** With **Confirm the Request Before Reading** on, the agent shows what
   it understood in a form before any document is read, and the user confirms or corrects it (see
   [The request form](#the-request-form)). By default the request is extracted as read, without a question, and the
   answer states how it was read (see [Without the form](#without-the-form)). A request from another agent, such as the
   Universal Agent, is never asked back.
3. **Take every document in scope.** Every document in the profile's collections and path filter is read, narrowed only
   by the confirmed location. A file the user names, by its path or only by its name, with or without the extension,
   means that file alone, not the folder it is in. No search decides which documents count, so a document is never
   missed because it words things differently from the request. A supplier, a party or a status is not a place but a
   *document condition* (*"from Acme"*, *"signed versions only"*), checked at the start of each document. A value the
   rows carry themselves, such as the supplier on each line of a statement, stays a condition on the rows, and so does a
   period on lines that carry their own date, such as *statement lines from February 2025*: it filters the rows and is
   not matched against the paths, since a statement's path names the day it was issued, not the days of its bookings. A
   year, a quarter or any other period is never a place either: it is read as dates and matched against the dates in the
   paths, so a document whose path dates it outside the period is not read (see
   [Periods and dates in paths](#periods-and-dates-in-paths)). With [Discovery mode](#discovery-mode) on, the model
   searches for the documents instead.
4. **Design the columns.** The columns are designed from the user's words, such as *date, item, amount, currency*. A
   condition like *"only hardware"* decides which rows are kept and never becomes a column. A category that only a
   contract or a rule tells apart, such as *subscription or order*, is filled in only where the document prints it and
   stays empty otherwise, because each document is read alone and a guess would differ from one to the next. Say what
   falls under each value to have it filled in: *"type (subscription: billed every month, order: the rest)"*. A record
   that fits none of the values you explained stays empty, unless one of them takes the rest, as here.
5. **Extract.** Every document is read and its matching records are extracted, many documents at the same time.
   Documents are read in overlapping parts, so a line on the last page is found and a line at the boundary between parts
   is not counted twice. A row that may not meet the condition is kept and marked *unsure* in a **Match** column, so a
   person can check it instead of it being dropped. A document whose start contradicts the document condition, for
   example by naming another supplier, is not read further: it gives no rows and is listed with its reason under
   "Skipped". A document whose start does not settle it is read whole, and its rows are marked *unsure, please check*.
   The period is part of that check only where the path leaves it open: a document whose path dates it wholly inside the
   period is not checked against it. An amount the document does not print is left empty rather than worked out. Where a
   table holds an amount before and after a discount and the two do not fit the discount in percent, the amount before
   it is left out, and the summary names the document with the figures read: they were misread, there is a further
   deduction, or the document is wrong. Documents with a row that has no amount after the discount are named too, since
   a total over them may be too low.
6. **Answer.** The answer shows the first rows of the table (up to 100), followed by the summary, and the whole table as
   a CSV file: attached to the answer in the chat, a download link through the API. A document that could not be read is
   listed under the table with the reason; the other documents' rows are unaffected. Documents that were read but gave
   no rows are named under "No rows from", so an empty result never looks like a missing clause. The rows are sorted by
   the first data column that holds a value, in the answer and in the CSV file alike: numbers and dates by value, text
   alphabetically, rows without a value last. The columns that name the source (collection, path and file) do not count.
   Contracts with the default columns are therefore sorted by date; to sort them by supplier, put the issuer first under
   **Columns**.

The chat shows each step as it happens: a line saying how many documents will be read, which columns the table has and
about how long it takes; a line when a long document starts; one line per document as it is extracted, with its first
rows ("12 of 150 · invoice.pdf: 3 rows — Laptop X1, 1,200; Dock D2, 180") or why it was skipped ("14 of 150 ·
initech-0412.pdf: skipped, Supplier: Initech AG"); and, while a document takes more than a minute, a line saying it is
still being read. An answer can take many minutes when many documents are read; the progress shows it is alive.

### Without the form

By default (**Confirm the Request Before Reading** off) the agent asks nothing back: no form, and no sample of a large
selection. It reads the request, extracts it within the profile's collections, path filter and
[ceiling](#when-more-documents-match-than-the-ceiling), and answers with the table. The same holds whenever another
agent asks, whatever the switch says, since nobody could answer a question there. This makes the agent usable from the
[Universal Agent](../13_universal_agent/) and for runs nobody watches.

Since nobody confirms the reading, the answer starts with the **request as understood**: the collections, the location,
the condition from the profile's instructions, if any, the document condition with its period, the filter condition and
the columns. The summary under the table then says how many documents were read, left out by their period or type,
skipped by the document condition, or judged unknown. A misread part shows there, and a follow-up message corrects it,
such as *"only invoices/2025"*. With [Discovery mode](#discovery-mode) on, the answer also says that the documents were
searched for, so some may be missing.

Write the request so it names what matters: the place (a collection or folder), the kind of document, the period, any
condition on whole documents and on rows, and the columns, for example *"Collection Finance: invoices from Hooli dated
2025, only hardware lines; columns: invoice number, date, item, amount"*.

### The Instruction section

The **Instruction** section states what a profile is for. It is switched on for every new profile and holds three
fields:

- **Instruction Prompt**: added after the agent's own instructions for every request of the profile, pre-filled with a
  default that tells the model to copy values exactly as printed and never to guess one. Add how documents are named,
  which folders hold what, or how to read a value. A condition written here, such as *only the contracts with Hooli*,
  applies to every request of the profile, together with any condition the request adds, and the answer names it as
  *Condition from the profile*. It is read apart from the request, so a request can narrow it but never replace it: when
  a request asks for something else (*"contracts with Initech"*), nothing is read, and the answer names both. It is
  still a model that reads the sentence, so use the collections, the path filter and the document type, which code
  enforces, for what a profile must never read.
- **Document Type**: the one type the profile reads. The list shows only the types ingestion classified in the profile's
  collections, with how many documents each holds, and how many documents have no type. Pick exactly one.
- **Columns**: the columns every table of the profile holds, in their order, picked from a list. Picking a type picks
  its default set, the values ingestion records for that type (for a contract: date, reference number, issuer,
  recipient, total amount, currency, period, related references, notice period, jurisdiction). Tick or untick them in
  the list, pick or clear them all with the box at its top, or type a name of your own (such as *line item*) in its
  search box and press Enter. Left empty, the type's default set applies. Changing the type replaces the columns only
  while they are still the previous type's set.

The type is strict. Only documents classified as it are read: a contract profile reads no service level agreement or
policy, an invoice profile no credit note, and documents ingestion did not classify are not read at all. Code enforces
this in the listing, search, ranking and reading tools, the request and the extraction. A request narrows within it and
never widens it: in a contract profile, *"all invoices"* reads nothing, and the answer says that this agent reads only
contracts. If the type picker shows documents without a type, run classification for the knowledge database (**Classify
existing documents** on the Knowledge page, see
[When documents are classified](../../8_knowledges/3_document_types/index.en.md#when-documents-are-classified)) so the
profile can read them.

The columns are fixed in the same way. Every table starts with them, whatever the request asks: a request can add
columns after them (*"contracts with Hooli, with the signing city"* adds *signing city*), never drop one, and a request
that names no column gets the profile's. The answer names them apart under **Request as understood**, as *Columns from
the profile*. With **Confirm the Request Before Reading** on, the form shows them with the request's columns, and a
column the user takes out in the form is added back.

With **Discovery mode** on, the model ranks documents by the type's description instead of by words it reads from the
request, since the profile already settled what its documents are.

What belongs where:

| In the Instruction section                   | In each request                            | Elsewhere in the profile                |
| -------------------------------------------- | ------------------------------------------ | --------------------------------------- |
| The one document type                        | The period                                 | Where to read: collections, path filter |
| The columns every table holds                | **Document Condition**, e.g. "from Hooli"  | The models and limits                   |
| How documents are named, how to read a value | **Filter Condition**, e.g. "only hardware" |                                         |
|                                              | Further columns                            |                                         |

Switch the section off to let each request choose its types (*"all contracts with Hooli"*, *"invoices from Hooli in
2025"*) and name its columns. One profile then serves any research task, and a request's type also reads documents of a
closely related type and documents with no recorded type, judged on reading. A tightly configured profile, with one
collection, a path filter and one type, suits recurring runs nobody watches; a profile with the section off suits
flexible use from the chat or from the Universal Agent.

A profile saved before the section existed has no type picked in it and keeps the document types and columns it stored
until an admin picks a type. The instructions it stored in the old **Instructions** field are no longer read: the
section's **Instruction Prompt** is a profile's only instructions, and a profile with the section off has none. See
[Updates and maintenance](../../3_deployment_guide/6_updates_and_maintenance/index.en.md#data-extraction-profile-instructions).

### Asked by the Universal Agent

A [Universal Agent](../13_universal_agent/) whose profile lets it ask other agents can ask a Knowledge Extraction
profile for a table, and calculate on it, compare it or combine it with other tables. The Universal Agent knows the
profile only by its **name** and **description**: it reads neither the collections nor the path filter nor the document
types. Write the description so it says what the profile reads and what it is for, naming the collections, for example
*"Extracts tables from the supplier invoices in the collection Finance/Invoices, from 2023 on."* The Universal Agent
then picks the right profile, and can name a collection or folder in its request, which the reading step takes as a
place within the profile's boundary.

One profile per purpose, such as one for invoices and one for contracts, each with a description like the one above,
lets a Universal Agent ask each for its table in one conversation. A collection the request names that the profile does
not read reads nothing, and the answer says so, so a description that names the wrong collection shows quickly.

### The request form

With **Confirm the Request Before Reading** on, every new table request is first asked back, in four parts, so a misread
part shows before any document is read:

| Part                   | What it says                                                                                                                                                                                                                                                | Alternative    |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| **Location**           | The folders or files to read. The hint lists the scope's largest folders with their counts.                                                                                                                                                                 | All documents  |
| **Document Condition** | Which documents count, such as *from Acme* or *signed versions only*, followed by the period that dates them, such as *dated between 2026-01-01 and 2026-03-31*; checked at each document's start. *Every document*, chosen or typed, drops the period too. | Every document |
| **Filter Condition**   | Which records the table keeps, such as *only hardware items*, or the lines of one supplier on a statement.                                                                                                                                                  | Every row      |
| **Values to extract**  | The table's columns. [What one row stands for](#what-one-row-stands-for) comes from the request; what you write here is read again and can change it.                                                                                                       | —              |

With **Discovery mode** on, two more parts follow: **Exact keyword(s)**, words the wanted documents literally contain (a
supplier's name, an invoice number), and **Semantic keyword(s)**, what the documents are about (*supplier invoice with
line items*). Both are optional hints for the search, never filters, and each offers *None*.

Each part is filled in as the model read it (*As understood: …*). The user keeps it, chooses the alternative, or writes
their own answer. A part the request did not name offers only the alternative.

Not every message gets the form. A *yes* to a [waiting sample](#when-more-than-100-documents-would-be-read) extracts it
at once, and a greeting or a question about the agent is answered without one.

**What each client shows.** In OpenWebUI the form is a dialog with one page per part, and the answers are listed in the
chat once it is sent. The dialog closes after four minutes without an answer, a limit OpenWebUI sets. If it is
cancelled, closes or cannot open, the same questions appear as a chat message, which has no time limit. Every other
client (the OpenAI-compatible API, the Teams and Slack bots, the web chat) shows that message, and the next message
answers it:

- *yes* (also *ok*, *ja*, *oui*, *sì*, *weiter*) extracts the request as understood;
- *no* (also *nein*, *non*, *cancel*, *stop*, *abbrechen*, *annuler*, *annulla*) declines it, and nothing is read;
- anything else is taken as a correction, such as *"Location: invoices/2024"*. The request is read once more with it and
  extracted, without a second form.

**Calculations are named, not done.** The agent lists values; it does not add them up. When a request asks for a sum, an
average, a count, a maximum or a comparison, the form says *"I don't calculate …"* and the table lists the value of
every record instead. The same notice stands under the table, so the total can be taken from the CSV file or asked of an
assistant that answers questions, such as the Knowledge Assistant.

### When more than 100 documents would be read

Only with **Confirm the Request Before Reading** on: reading every document of a large scope takes long, so above 100
documents the agent first asks. The answer shows:

- how many documents would be read and about how long that takes;
- what the table would hold: its columns and which rows are kept;
- a **sample** table from five of the documents, those most likely to hold what was asked for: the documents closest in
  meaning to the request; when that ranking places none, or with **Discovery mode** on, documents whose text names what
  identifies them (a supplier, a number), then those containing typical words of the wanted lines;
- how the documents break down **by folder**, **by year in the path** and **by collection**;
- what you can do: reply *yes* to read all of them in one answer, or narrow the request, for example to one folder or a
  shorter period.

The sample can hold no row, for example when the wanted records are rare; the answer then says so and still shows what
the table would hold. Asking something new instead of *yes* replaces the waiting request. Confirming needs the same
conversation, so a client of the OpenAI-compatible API passes the conversation's `thread_id` in `metadata` with every
message, as the chat UI does.

### When more documents match than the ceiling

**Most Documents per Table** (1000 by default) is the most documents one table reads; documents of unknown type count.
Above it nothing is read. By default the answer says how many documents match, what the request was read as, and how the
matching documents break down by folder, year, type and collection, counted over all of them, so the request can be
narrowed. With **Confirm the Request Before Reading** on, the answer shows a sample instead and lists the folders and
years of the first 1000 documents by path without counts, since the rest were not looked at.

### What one row stands for

The request decides it, not the columns alone: *"number, date and amount of all invoices"* gives one row per invoice,
with its final total including tax, and *"all line items of invoice 4711"* gives one row per line item. A question about
one product, such as *"what did hosting cost on the 2025 invoices"*, gives the line items for it, not the invoices'
totals. The answer names it under **Request as understood**, as *One row per*. If it is not what you meant, say so in
the request, for example *"one row per line item"*.

### Discovery mode

A profile can switch on **Discovery mode**. Once the request is read (and confirmed, where the profile asks), the model
finds the documents with four tools: it lists their paths, searches their text for exact terms such as a supplier name,
ranks them by meaning to find documents written in other words or another language, and reads a document when unsure.
The confirmed keywords guide it: the exact keywords go to the text search, the semantic keywords to the ranking. It then
selects the documents to read, and only those are extracted. This is faster on large collections, but a document the
search does not find is missing from the table. The search is bounded by **Maximum Decisions** and **Maximum Tool
Calls**; at the limit the agent selects by folder and checks the request's conditions in each document, and the answer
says so.

Whatever the search chose, the confirmed parts decide: the confirmed **Location** replaces any path the search set, the
confirmed **Values to extract**, **Document Condition** and **Filter Condition** are what is extracted, and the
confirmed period is applied to the dates in the paths of the documents the search selected. The search is told not to
select by a year: the count `select_knowledge_documents` reports is taken before the period is applied, unless the
search passes the period itself.

Without Discovery mode, ranking by meaning only decides which documents are sampled and read first; no document is ever
left out because of its rank.

::: warning Profiles saved before the rename
**Discovery mode** replaces the profile setting **Search for the Documents First** and now sits under **Knowledge
Documents**; the **Rank Documents by Meaning** checkbox is gone, since ranking is always offered. The old values are
ignored: a profile that had the search switched on reads every document until **Discovery mode** is ticked again.
:::

::: tip Which mode for which profile
Reading every document is the safe default: nothing is missed. When a request names one supplier or party among many in
the same folders (*"Acme's 2025 hardware"* over every supplier's invoices), the **Document Condition** skips each other
supplier's document after its first part, so its rows never reach the table; but every document still costs at least one
model call, and a document whose start does not name its supplier is read whole and marked for checking. Where the
database records each document's supplier, many of those documents are left out before they are read; see
[Suppliers, brands and other names](#suppliers-brands-and-other-names). For profiles used for such exact, narrow
requests over large mixed collections, switch on **Discovery mode**: only the documents the search selects are read,
which is faster and cheaper, at the risk that a document the search does not find is missing.
:::

### Periods and dates in paths

A period the request names, such as *"the 2025 invoices"*, *"Q1 2026"* or *"since March 2025"*, is read as its first and
last day, never as a folder: a corpus without year folders is read the same way as one with them. The agent then
compares the period with the date each selected document's path gives it, by code, before any document is read. A period
on rows that carry their own date, such as statement lines, bookings, transactions or time entries, is not compared with
the paths: it stays a condition on the rows, so no statement is left out by the date in its path.

A model can still read *"invoice totals 2025"* as the folder `invoices/2025/**` next to the period, which would leave
out every invoice without a date in its path. So before the form is shown, the agent takes such date folders out of the
locations the first reading wrote: a folder that is nothing but a date (`2025`, `2025/q1`, `2025-03`) and lies within
the period is replaced by "any folders", so `invoices/2025/**` becomes `invoices/**` and `2025/**` becomes every
document. It runs after a file the message names has replaced the folder the model made of it, so the widened folder is
read next to the file. Without discovery the location only ever widens. In [Discovery mode](#discovery-mode) the widened
Location is what the search is told, and the search's own selection decides which documents are read. A date folder
outside or wider than the period (`invoices/2024/**`, or `invoices/2025/**` for Q1 2025), a folder that names more than
a date (`invoices-2025`), a path the user writes, in this message or an earlier one and with `/` or `\` (*"from
invoices/2025"*), a regular expression and a Location typed into the form stay as they are. When the form's dialog keeps
the Location as shown and another part is written, the request is read once more and the same date folders are taken out
again, while a file or a folder path written into that part is read.

| A path such as                                                               | is dated                   |
| ---------------------------------------------------------------------------- | -------------------------- |
| `invoices/2025/a.pdf`, `invoices_2025/a.pdf`                                 | the year 2025              |
| `2026/03/a.pdf`, `2026-03/a.pdf`, `März 2026/a.pdf`, `202603/a.pdf`          | March 2026                 |
| `2026-04-06_scan.pdf`, `20260406.pdf`, `06.04.2026.pdf`, `6. April 2026.pdf` | 6 April 2026               |
| `Q1 2026/a.pdf`, `2026_Q1/a.pdf`, `1. Quartal 2026/a.pdf`                    | the first quarter of 2026  |
| `Kontoauszug_01.01.2025-31.03.2025.pdf`, `Jan-März 2025/a.pdf`               | 1 January to 31 March 2025 |
| `1-15 März 2025.pdf`, `du 1 au 15 mars 2025.pdf`                             | 1 to 15 March 2025         |

- **Folders nest.** `2026/03/14/a.pdf` is 14 March 2026. A month, quarter or day folder counts only under a folder dated
  as a year or a month; month names are read in German, English, French and Italian.
- **Day first.** Numeric dates are read day first, as in Switzerland: `04-06-2026` is 4 June 2026. A date that does not
  exist that way, such as `04-13-2026`, gives no date; the parts are never swapped. A two-digit year is read only in
  `06.04.26`.
- **Counters are fine.** `Scan_2025-03-15_001.pdf` and `2025-03-15-0001.pdf` are 15 March 2025.
- **A month by its number.** `03 März 2026/` is all of March 2026, since a two-digit number equal to the month's own may
  number the month; `3. März 2026` and `15 März 2026` are days.
- **Doubt gives no date.** A path whose date might not contain the document's true date gives none: an ambiguous
  two-digit year (`06-04-26`), listed months, quarters or days no range covers (`Jan_Feb_2025`, `Q1_Q2_2025`,
  `1 und 15 März 2025`), a date that is one end of an open period (`ab 2020`, `seit März 2025`, `ab Mitte 2020`,
  `up to 2019`, `2020-heute`, `Archiv bis 2019`, `2024 und älter`, `2020 onwards`, `2020 to date`, `2020+`, `-2019`), a
  number with a spaced dash before a month (`Kapitel 3 - März 2025`), a range of years (`2025-2026`, `FY2025`), a year
  glued to letters, even next to another date (`Offerte_2024_rev2025.pdf`, `2025er Rechnungen/2024-12-30.pdf`), a number
  behind an identifier (`Nr. 2024`, `SIA 2024`, `v2025`), a year before 1990 or after next year, and folders whose dates
  contradict each other (`2025/20260406.pdf`).

Each selected document is then:

- **in the period**, when its path dates it wholly inside: read, and not checked against the period;
- **across the period's edge** or **without a date in its path**: read, and checked against the period at its start,
  with the document condition;
- **outside the period**: not read.

A document is left out only when its path clearly dates it outside the period. The summary names the period with the
document condition, then a **Period by path** line with how many documents were dated in or across it, how many were
left out and how many have no date in their path, and lists up to ten of the paths left out. When the period leaves out
every document, the answer says how many it left out, names some of them and the years they are dated in, so a request
for the wrong year shows at once.

::: warning Month-first dates and postcodes
A file name written month first, such as `04-06-2026` for 6 April, is read as 4 June, so an April request leaves it out.
A folder named after a postcode inside the year range, such as `2000 Neuchâtel`, reads as the year 2000. The list of
paths left out under the table shows both.
:::

The Universal Agent's `list_knowledge_documents` tool takes the same period as `period_start` and `period_end`. See the
ADR `2026_11_21_document_periods_matched_against_path_dates_by_code`.

### Suppliers, brands and other names

In databases that record [document types and attributes](../../8_knowledges/3_document_types/), a request that names a
supplier, a customer or another party, such as *"receipts from Larry's"*, is first compared with the names recorded for
each document. That saves reading every other supplier's documents. The recorded name is not always the one you know a
document by, though: a franchise receipt is recorded under the company that runs the restaurant, and an invoice billed
to an agency under the agency.

A document recorded under another name is therefore left out only after its text has been searched for the name you
asked for:

- **The text contains the name:** the document is kept, and its start is checked against the document condition. For
  these documents the check also knows that a shop may trade under a brand while another company runs it. A name that is
  only mentioned, such as a gift card the shop sells or an advertisement, should not count. A model decides this, so it
  can be wrong in either direction; a document it rejects is listed under "Skipped" with the reason.
- **The text does not contain the name:** the document is left out. Whole words are compared, so *dm* does not match
  *admin*, and *Larry's* also finds `larrys.ch`. A name that is spelled differently or misread in a scan is not found.

A document that fails the request for another reason, such as its type, date, amount or number, is left out without this
search. If the recorded values would leave out every document, none is left out: each is read and checked against the
document condition instead.

Under **Type and attributes**, the summary says how many documents matched, were left out or had no recorded value, and
how many were kept for a name in their text. When a recorded name alone left documents out, a line **Matches may be
missing** gives their number and the reason:

| Reason                                           | What helps                                                        |
| ------------------------------------------------ | ----------------------------------------------------------------- |
| The name was not found in their text             | Ask again with another spelling, or with the name of the company. |
| Reading them too would exceed the document limit | Narrow the request to a period or folder.                         |
| Their text could not be searched in time         | Ask again, or narrow the request to a period or folder.           |

The line appears with most requests that name one party among many, also when nothing is missing. It says that those
documents were not read, not that a wanted one is among them.

### Long documents

A document longer than **Longest Fully Read Document** (500,000 characters by default, a few hundred pages) is read only
in its relevant parts: its opening, which states what every row shares, and the parts where the wanted lines most likely
are. Its rows are marked **(partly read)** next to the file name, and the summary lists it under "Partly read (rows may
be missing)", because a line in a part that was not read is not found. When an assistant later gives figures over rows
of such a document, a notice apart from its answer names it. See the ADR
`2026_10_21_partial_reads_of_long_documents_in_record_extraction`.

A long document that fails the document condition is read only in its first part: its start decides, and its other parts
are not read at all. See the ADR `2026_11_18_document_condition_judged_in_the_first_extraction_window`.

## What it does *not* do

- **It does not compare or reconcile documents.** Matching an invoice line to its contract line, or flagging deviations,
  is a different task.
- **It does not keep the file forever.** The CSV file is kept for seven days; the copy attached to a chat stays with the
  chat. When a later question needs a table that is gone, an assistant working on it says so, and says when it extracted
  the rows again, since the new table can have other rows.
- **It never reads outside its scope.** Only the profile's collections are used, narrowed to those the asking user may
  read and to the profile's path filter. A request that clearly names another collection (*"from the collection
  contracts"*, *"tangdrive/invoices"*), or that picks only such collections with `#`, reads nothing, and the answer says
  which collections the agent reads. Named next to a collection or folder it does read (*"from the collections invoices
  and contracts"*, *"from the folder hooli and the collection contracts"*), the other one is left out and the answer
  says so. When the wording could as well mean a type of document (*"the amounts from contracts"*), the request goes
  ahead and a line at the top says where the table comes from; a file the user names outside the scope is reported as
  not found, never replaced by a similar one.

## Limits

Every request is bounded, and nothing is cut without the answer saying so:

| Limit                           | What happens at the limit                                                                                   |
| ------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| **Most Documents per Table**    | Above it nothing is read; the answer gives the number of matches and how to narrow the request.             |
| **More than 100 documents**     | Only where the profile asks: a sample first; everything is read once the user confirms.                     |
| **Longest Fully Read Document** | A longer document is read in its relevant parts and its rows are marked *partly read*.                      |
| **Model Calls at Once**         | How many extraction calls one agent instance makes at the same time; bounds the load and how long it takes. |
| **Maximum Decisions / Calls**   | Only with **Discovery mode**: the search stops and the agent selects by folder.                             |
| **Rows shown in the answer**    | The first 100 rows (fewer when they are very long); the CSV file holds every row, with every cell complete. |

If a collection the sample was taken from is no longer available when you confirm, nothing is read and the answer says
so; ask again to extract from what is available.

## Setting it up

1. **Grant the blueprint.** The Knowledge Extraction Agent is not part of a new tenant's default set; a sysadmin grants
   it (see [Access control](../../16_multi_tenancy/4_access_control/)).
2. **Create a profile.** In **Admin > Agents > Blueprints**, select **Knowledge Extraction Agent** and click **Create
   Profile**, or start from the **Document Tables** template. If the Universal Agent is to ask it, describe in the
   profile's description what it reads, naming its collections (see
   [Asked by the Universal Agent](#asked-by-the-universal-agent)).
3. **Choose the collections.** Under **Knowledge Tool**, list the databases and collections the agent works on. Saving
   checks that you may read them.
4. **Set a path filter** (recommended). Under **Knowledge Documents**, a pattern such as `invoices/**` limits the agent
   to matching documents; it can never look outside it. Every request reads every document in this scope, so a narrow
   scope keeps answers fast.
5. **Fill in the Instruction section.** Pick the one **Document Type** the profile reads, check the **Columns** it fills
   in, and add to the **Instruction Prompt** what the model should know about these documents (see
   [The Instruction section](#the-instruction-section)).
6. **Choose the models.** The main model reads the request and designs the columns. The **Extraction Model** reads each
   document; a smaller, cheaper model works well.
7. **Review the limits** and save.

## Configuration reference

| Field                                                     | Default     | Description                                                                                                                            |
| --------------------------------------------------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **Instruction**                                           | on          | Off: each request chooses its types and columns, as described in [The Instruction section](#the-instruction-section).                  |
| **Instruction > Instruction Prompt**                      | a default   | Added to the agent's instructions, e.g. how to read a value, or a condition every request shares and none can replace; not the period. |
| **Instruction > Document Type**                           | —           | The one type the profile reads, among those classified in its collections. Strict: no related type, no unclassified document.          |
| **Instruction > Columns**                                 | type's set  | Columns every table holds first; a request adds columns after them, never drops one.                                                   |
| **Knowledge Tool > Collections**                          | —           | The databases and collections the agent works on.                                                                                      |
| **Knowledge Documents > Document Path Filter**            | *(empty)*   | Only documents whose path matches this pattern, e.g. `invoices/2025/**`.                                                               |
| **Knowledge Documents > Discovery mode**                  | off         | Let the model search for the documents and read only those it selects; the form then also asks for keywords.                           |
| **Table Extraction > Confirm the Request Before Reading** | off         | Ask the user to confirm the request in a form, and a sample above 100 documents, before reading. Never asked when another agent asks.  |
| **Table Extraction > Extraction Model**                   | main model  | The model that reads each document and extracts its rows.                                                                              |
| **Table Extraction > Most Documents per Table**           | `1000`      | Above it nothing is read, and the answer says how to narrow the request.                                                               |
| **Table Extraction > Longest Fully Read Document**        | `500000`    | Longer documents (in characters) are read in their relevant parts.                                                                     |
| **Table Extraction > Model Calls at Once**                | `12`        | Extraction calls one agent instance makes at the same time.                                                                            |
| **Tools > Maximum Decisions / Maximum Tool Calls**        | `15` / `30` | How long the model may search, with **Discovery mode**.                                                                                |
