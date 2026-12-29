# A Collection Outside the Profile Is Refused

## Context

A Data Extraction profile reads the collections an administrator picked. A request may name another one, such as *all
contracts from the collection contracts* to a profile that reads only invoices. The model that reads the request knows
only the collections in scope and had no field for an unknown one. It left the location empty, which means every
document in scope, or took a collection it knew. The table then held other documents, and nothing said so. Asked through
a Universal Agent, the user was told that the collection holds only invoices.

## Decision Drivers

- *A table never passes for the content of a collection that was not read.*
- *A valid request is never refused.* Collections are often called what their documents are, so *all contracts* and *the
  collection contracts* differ only in the wording.
- *The answer does not reveal whether a collection exists* that the user may not know about.

## Decision

- The reading reports the names of collections the scope does not list. Code keeps only names the user wrote and that
  match no collection or database in scope. The name of a folder or file in scope is kept only when the wording calls it
  a collection: *from the collection contracts* does not mean the folder contracts.
- Code refuses such a name only when the message being answered clearly calls it a collection: next to a word for a
  collection in German, English, French or Italian, or written as `database/collection`. Nothing is read, and the answer
  names the collections the agent reads.
- A known collection or folder named beside the unknown one is read, and the answer says which one was left out. The
  wording has to name it as a place: next to a word for a collection or folder, as a path, or joined to the unknown one
  (*from invoices and from the collection contracts*). Any other location is dropped, since the model puts a known
  collection in place of the unknown one: *all invoices from the collection contracts* reads nothing.
- A name that is not clearly a collection, or that only an earlier message named, does not stop the request. A line at
  the top of the answer says that it is not a collection this agent reads and where the table comes from.
- `#` references that all lie outside the profile are refused the same way, without a model. The answer also says that
  the user may lack access, since a collection of the profile the user may not read is ignored as well.

Rejected: comparing the message with every collection of the platform. It misses misspelled names and would tell a user
about collections they may not read. Also rejected: letting the model alone decide, since models take *all contracts*
for a collection of that name.

## Consequences

- A name the model does not report still leads to a table of other documents; the location in the *request as
  understood* is then the only sign.
- *The amounts from contracts* gets a table and a line instead of a refusal.
- The words for a collection are a fixed list, to be extended with every new language.
