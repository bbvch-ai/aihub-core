# Profile Instruction Section Reads One Type

## Context

After the change to unattended extraction, a Data Extraction profile bounded its tables by collections, path glob and a
list of document types (ADR `2026_12_17_profile_document_types_bound_table_extraction`), with columns fixed separately
(ADR `2026_12_18_profile_columns_lead_every_table`) and free-text instructions in a third place. Reviewing the form, the
product owner found that it did not state what a profile is for. The settings that define a profile's purpose were
spread across three sections, the type list offered every catalog type whatever the collections held, and a type also
let related and unclassified documents through, so a "contracts" profile read service level agreements.

## Decision Drivers

- *One place states a profile's purpose*: what it reads, what its table holds and what the model should know.
- *A profile reads what it says it reads*: an admin who picks contracts gets contracts, and nothing a classification
  mix-up let through.
- *Only choices that can match*: the types offered are those ingestion found in the profile's collections.
- *Per-request parts stay in the request*: period, Document Condition and Filter Condition.
- *Existing profiles keep their types and columns* without a migration.
- *No hidden instructions*: what the model is told comes only from what the form shows.

## Decision

- The KEA form gets an **Instruction** section (`ProfileInstructionConfig`), switched on for new profiles, holding the
  instruction prompt (pre-filled with a default), exactly one document type (required, `DocumentTypeSelect`) and the
  columns. The section replaces the old Instructions field, the Document Types list and the Columns field on the form.
- A new core form element, `DocumentTypeSelect`, offers every catalog type but `OTHER` with its default columns. The
  Admin UI shows only the types found in the form's collections, with counts and the untyped count, from a new endpoint
  `POST /{tenant_id}/knowledge/document-types` (readable collections only).
- A picked type is **strict**: `DocumentMetadataFilter.strict` excludes related types and documents with no type,
  `OTHER` or a retired type, so no document is opened to judge its type. The KEA validator maps the section onto the
  fields the capabilities read (`instructions`, `knowledge_documents.document_types` with `strict_types=True`,
  `record_extraction.columns`), so `extract_records` asked by the Universal Agent applies the same boundary. Without a
  profile type, as in the Universal Agent's own requests, the non-strict rule of the earlier ADR is unchanged.
- Default columns are the attributes ingestion records for the type (`DocumentTypeCatalog.applicable`, without the
  derived `parties`). The admin may edit them; an empty field means the type's default set.
- Document Condition and Filter Condition stay fixed slots filled from each request; the prompt has no placeholders an
  admin could break.
- With discovery on, the semantic keyword (`document_kind`) is the type's description rather than words from the
  request.
- The section's prompt is a profile's only instructions, with or without a picked type; with the section off a profile
  has none. The old `instructions` field is removed, and text stored in it is never read: it was hidden from the form,
  so an admin could neither see nor change it.
- A profile stored without a picked type keeps its stored types and columns; nothing is rewritten.

## Consequences

- A typed profile can miss documents that are of its type but classified as another or not yet classified, and the
  answer does not say how many it left out. The type picker shows the untyped count so an admin sees what is left out.
  Unclassified documents are not read until they are classified: the remedy is to run classification again for the
  knowledge database (**Classify existing documents** on the Knowledge page), not to let them through. Documents
  classified as another type are left out too; that is accepted as the cost of a profile reading only its type.
- A condition in the instruction prompt is read as part of every request (*only the contracts with Hooli*), next to the
  request's own conditions, rather than as a note the reading step may ignore. Amended by ADR
  `2026_12_28_profile_condition_read_apart_from_the_request`: it is read in a call of its own.
- Collections ingestion has not classified offer no type, so such a profile cannot be saved with the section on until
  classification or a backfill runs; switching the section off restores the request-chosen behaviour.
- The behaviour of profiles saved before this change differs from new ones until an admin picks a type.
- Profiles that relied on the old instructions answer without them until an admin writes them into the section's prompt;
  the update notes say so.
- This amends ADR `2026_12_17_profile_document_types_bound_table_extraction` for profiles with a picked type, and moves
  the columns of ADR `2026_12_18_profile_columns_lead_every_table` into the section.
