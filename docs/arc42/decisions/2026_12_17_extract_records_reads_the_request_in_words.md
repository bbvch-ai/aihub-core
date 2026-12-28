# extract_records Reads the Request in Words

## Context

The Knowledge Extraction Agent reads a chat message with one structured call (`ExtractionRequestReading`) into places,
document types and attributes, a period, a condition on whole documents, a condition on rows and columns. The Universal
Agent's `extract_records` took structured arguments the calling model filled instead: `any_of` criteria, `fields`,
`instructions` and keyword hints, with no period, types or document condition. The same request therefore gave different
criteria through the two agents, and a calling model had to find and select the documents first. Earlier plans added the
missing criteria as tool arguments one by one.

## Decision Drivers

- *Same request, same criteria*: a request must read the same through the agent and through the tool.
- *No document missed for its wording*: whole-scope reading, as the agent does, rather than a model's search.
- *One input*: structured arguments next to the words could disagree with them, and the boundary rule would then
  intersect them into an empty selection.

## Decision

- `extract_records` takes the whole request in words (`request`), or `confirm_sample`, and nothing else.
- The request is read by the agent's own reading step, moved into the `RecordExtraction` capability
  (`WholeScopeRequest`, `ExtractionRequestReading` and their models), as a one-message conversation without profile
  instructions. Every document in scope at the places it names is read, within the profile's glob and ceiling.
- The request form, where the profile asks for it, shows and applies the same four parts as the agent's (amended
  2026-12-27, private#520; at first it asked places, rows and columns only): Location, Document Condition with the
  period in words, Filter Condition and Values to extract. What the user writes, in the dialog or as a typed reply, is
  read once more and extracted without a second form (`ExtractionRequestAnswers`, moved into the capability). Dropping
  the Document Condition drops the period, types and attributes with it. A reply that is no table request goes back to
  the model. A corrected table is added to the user's own message in the tool loop, with what they typed: told only in
  the tool result, the model went on with the request as first written. The addition names the one table it changes,
  says that its earlier version is no longer wanted and that the rest stays: told of a changed request, the model
  dropped the second table of a message, and told only what the table is now, it extracted the earlier version as well.
- The summary starts with the request as understood.

## Consequences

- The Universal Agent gets periods, document conditions, types and attributes without new tool arguments, so the tool
  argument parts of #520 and #572 fall away for `extract_records`. `select_knowledge_documents`, which reads no words,
  takes the period as arguments so that its count matches what an extraction of that period reads.
- The model no longer needs to search or select documents before extracting; its prompt and the tool description say to
  pass the complete request. A follow-up such as "the same for 2024" must be written out by the model, since the reading
  sees only the request.
- One small model call per extraction is added for the reading.
