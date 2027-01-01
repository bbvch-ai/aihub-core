# Kind of Document Judged in a Call of Its Own

## Context

A request or a profile's instructions can name a kind of document narrower than its type: *all transportation
agreements*, *this profile reads only hosting agreements*. Two things went wrong:

- The kind was lost. The prompt that reads a request told the model to keep a type such as *contract* and never to write
  the document's kind into `document_condition`; the prompt that reads a profile's instructions
  (`2026_12_28_profile_condition_read_apart_from_the_request`) had no place for a kind either. Every contract was
  extracted.
- When a model wrote the kind down anyway, the check of each document let too much through. The verdict is the first
  field of the call that also extracts (`2026_11_18_document_condition_judged_in_the_first_extraction_window`). Told
  that one record is one transportation agreement, the model named the right kind in its reason ("a distributor
  agreement") and still answered "yes", so as to have a record to return.

On 103 public contracts, 13 of them about transportation, Gemma-4-31B kept all 13 and 21 of the other 90.

## Decision Drivers

- *No document of another kind* in the table, and *no document of the right kind lost*.
- *A doubtful document is marked "unsure"*, not dropped and not passed as certain.
- *Requests without a kind behave as before*: prompts, calls and windows.
- *A type alone is not a kind*: *all invoices* and *all contracts* must not start a check.

## Decision

- **The kind is its own field.** The readings of the request and of the profile's instructions each gain
  `kind_condition`. Code joins the two (`bounded_kinds`): a document must be of both. A request for another kind than
  the profile's is refused with both named, like another supplier.
- **Code removes what is no kind**: the name of the type "contract" itself (*agreements*, *Verträge*), and a document
  condition that only repeats the kind.
- **A conflict needs a limit of the same sort.** Code keeps a conflict the model names only when the profile limits
  that: a kind is no conflict with a profile that names only a supplier.
- **Whether two kinds conflict is asked once, with the check a document gets** (`RequestedKind`), on the requested kind
  as a title. The model that reads the request called *leases* a conflict with *only rental agreements*, and refused
  what the profile allows. Only `other` is a conflict; a relation left open goes ahead, as every document is still held
  against both kinds.
- **A document condition the user writes into the form replaces the kind too**, in code: a model that reads the
  conversation again keeps the old kind, and every other contract would be skipped.
- **The kind is judged first, in a call that extracts nothing** (`DocumentKindCheck`). It reads the title and the
  opening, writes down the document's own kind, and then how that relates to the requested one: `same`, `similar`,
  `other` or `unknown`. Code turns `other` into a skip and `similar` and `unknown` into "unsure". Asking for the
  relation leaves a near miss somewhere to go other than "yes".
- **All other conditions stay where they are**, in the first window. A supplier or a status often stands below the
  opening, which is why a separate call was rejected for them; the kind stands in the heading.
- A malformed answer leaves the kind open: the document is read and marked for checking.

Rejected:

- *A stricter rule in the extraction prompt*: the model already names the right kind there; its verdict follows the
  record it is asked for.
- *Matching the kind against the title in code*: file names such as `scan-0042.pdf` say nothing, and *Mietvertrag* and
  *rental agreement* are the same kind.

## Consequences

- Checked with Gemma-4-31B, Kimi K2.6 and DeepSeek V4.1 Flash on the same 13 contracts and 60 of the others: all 13 were
  kept by each model, two of 180 answers were unsure and one passed another contract as certain.
- Neighbouring kinds are a matter of judgement. A consulting agreement among *service contracts* is kept, as certain or
  marked unsure depending on the model, while DeepSeek leaves out some that another reader would keep. The skipped
  documents are listed with their own kind, so the user can see and correct it.
- One more short call per document, only when a kind is named, and one for the request when the profile names a kind in
  other words. It replaces the first window for every document of another kind, so a narrow request over a large
  collection is faster than before.
- The kind is still judged by a model. A document whose heading and content disagree, for example a transportation
  contract filed as an appendix, can be judged wrongly.
- With Discovery mode on, the search selects by meaning and the kind is checked on what it selected.
- `extract_records` of the Universal Agent reads its request through the same step and gets the check with it.
