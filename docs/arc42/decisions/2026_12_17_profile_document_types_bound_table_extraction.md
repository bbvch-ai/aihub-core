# Profile Document Types Bound Table Extraction

## Context

Without the request form (ADR `2026_12_17_table_extraction_asks_back_only_where_the_profile_says`), nobody confirms
how a request was read before documents are read. bbvch-ai/aihub-core-private#573 asks that a Data Extraction profile can
be configured tightly for runs nobody watches, with the configuration as the outer boundary and the prompt only
narrowing it, as `#` collections already narrow a profile's collections. Document types were only a request filter
(ADR `2026_11_26_documents_selected_by_ingested_type_and_attributes`), which is set aside when it would leave nothing,
so it could not serve as a boundary.

## Decision Drivers

- *Code enforces the boundary*: a model's reading may vary; what a profile may read must not.
- *No right document lost without a word*: classification mixes related types up and leaves some documents unclassified.
- *One profile can still serve any request*: an empty list must keep today's behaviour.

## Decision

- A Knowledge Extraction Agent profile may list `document_types`. Empty means every type.
- The types restrict the run's scope like the path glob, before anything reaches a model: listing, reading, search and
  ranking results, the selection the extraction resolves, and the request form's places. Documents of a related type or
  without a recorded type stay and are judged on reading. Unlike a request's metadata filter, the boundary is never set
  aside: a scope holding none of its types holds nothing.
- The request is read with the types outside the boundary listed as well, so a request for them is read as such. A
  reading that names only types outside the boundary reads nothing and answers which types the profile reads.
- Types named in the profile's instructions count like types the request names.

## Consequences

- A tightly configured profile reads the same documents on repeated runs whatever the request adds, and a broad profile
  is unchanged.
- The Universal Agent gets no type field; its type filter comes from the request's words (see ADR
  `2026_12_17_extract_records_reads_the_request_in_words`).
- Search results count documents before the type boundary, so a page may show fewer documents than its count says.
