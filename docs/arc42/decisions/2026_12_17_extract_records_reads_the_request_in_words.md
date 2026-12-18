# extract_records Reads the Request in Words

## Context

The Knowledge Extraction Agent reads a chat message with one structured call (`ExtractionRequestReading`) into places,
document types and attributes, a period, a condition on whole documents, a condition on rows and columns. The Universal
Agent's `extract_records` took structured arguments the calling model filled instead: `any_of` criteria, `fields`,
`instructions` and keyword hints, with no period, types or document condition. The same request therefore gave
different criteria through the two agents, and a calling model had to find and select the documents first. Both issues
bbvch-ai/aihub-core-private#520 and #572 planned to add the missing criteria as tool arguments one by one.

## Decision Drivers

- *Same request, same criteria*: a request must read the same through the agent and through the tool
  (bbvch-ai/aihub-core-private#573).
- *No document missed for its wording*: whole-scope reading, as the agent does, rather than a model's search.
- *One input*: structured arguments next to the words could disagree with them, and the boundary rule would then
  intersect them into an empty selection.

## Decision

- `extract_records` takes the whole request in words (`request`), or `confirm_sample`, and nothing else.
- The request is read by the agent's own reading step, moved into the `RecordExtraction` capability
  (`WholeScopeRequest`, `ExtractionRequestReading` and their models), as a one-message conversation without profile
  instructions. Every document in scope at the places it names is read, within the profile's glob and ceiling.
- The request form, where the profile asks for it, shows the reading's places, rows and columns; the period, types and
  document condition stay as read.
- The summary starts with the request as understood.

## Consequences

- The Universal Agent gets periods, document conditions, types and attributes without new tool arguments, so the tool
  argument parts of #520 and #572 fall away.
- The model no longer needs to search or select documents before extracting; its prompt and the tool description say
  to pass the complete request. A follow-up such as "the same for 2024" must be written out by the model, since the
  reading sees only the request.
- One small model call per extraction is added for the reading.
