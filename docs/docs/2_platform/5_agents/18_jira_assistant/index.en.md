---
title: Jira Assistant
description: A chat assistant that answers a request from the live tickets of its Jira projects — release notes, a ticket review or a question about tickets, as its instructions say.
---

# Jira Assistant

The **Jira Assistant** answers from the tickets in Jira as they are right now. Ask it *"Release notes for 2.0"*, *"How
many bugs are still open?"* or *"Why was ABC-12 postponed?"*.

What it answers is up to the administrator. One blueprint covers many uses, each a profile with its own instructions:
release notes for customers, a quality review before sprint planning, questions about a release or a sprint. Three
templates ship with it.

It works with **Jira Cloud** and **Jira Data Center**, and it only reads: nothing is ever written to Jira.

::: info Testing on Jira Data Center
Without tool loop mode, the assistant was tested with Jira Data Center 10.3.29, and the connection and queries also with
11.3.15. **Tool loop mode** was tested there with a simulated Jira only. Try it with your own Jira before you rely on
it.
:::

## Two ways of answering

Each profile answers in one of two ways. The checkbox **Use tool loop mode** decides which:

|                       | Without tool loop mode                                              | With tool loop mode                                                               |
| --------------------- | ------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| **Good for**          | Texts about a whole release: release notes, quality reviews         | Questions: how many, which, who, when, why                                        |
| **How it works**      | Reads every matching ticket in full, then writes one answer         | Looks things up in several steps and loads only what the question needs           |
| **Can read**          | Title, description, type, status, versions, labels, components      | Also people, dates, comments, history, linked tickets, pictures, sprints and more |
| **Numbers**           | The platform counts tickets, types and statuses; the model the rest | The platform counts, adds up and works out the shares                             |
| **At most**           | 300 tickets, as long as they fit the model's input                  | 2,000 tickets for each look-up                                                    |
| **Used by templates** | Release Notes, Ticket Quality Review                                | Ticket Questions                                                                  |

Tick the box when people ask questions. Leave it off, as it is by default, when every ticket has to end up in the text.
If you need both, create two profiles.

Profiles that existed before the checkbox was added keep answering without tool loop mode until an administrator ticks
it.

## Who sees what

::: warning Users see what the Jira account sees
The assistant does not know who is asking. Everyone who may use the profile sees what its **Jira account** may read, not
what they could see in Jira themselves. Choose the account accordingly.
:::

- **In the permitted projects, everything the account may read can reach the answer.** With tool loop mode, that
  includes internal and restricted comments, the change history, and the names of the people who reported, own, changed
  or commented on a ticket.
- **Tickets elsewhere are named, never opened.** When a readable ticket refers to a ticket outside the permitted
  projects or the fixed filter, e.g. as a link or a parent, its key, title, status and type can be shown.
- **Sprints are shown as they stand on a ticket,** with name, dates and goal, even when another team created them.
- **What was looked up stays with the chat.** With tool loop mode, the ticket text, comments and history that were
  looked up are kept with the chat's data, not only the answer. A ticket that is deleted or restricted in Jira later can
  still be read there.
- **After a change to the profile, earlier results are not used again.** This holds for another Jira address, account,
  project list, fixed filter or list of additional fields. What is already written in the chat stays.
- **Pictures are not anonymised.** They go to the profile's model as they are, even when the platform masks personal
  data in text.

To keep restricted comments out of the chat, use an account that cannot read them.

## With tool loop mode

The model answers with three look-ups that only read: **Find tickets**, **Count tickets** and **Read tickets**. It
decides which it needs, reads the results and looks up more until it can answer.

### What you can ask

| About                 | For example                                                                                          |
| --------------------- | ---------------------------------------------------------------------------------------------------- |
| **Numbers**           | *"How many open bugs does each project have?"*, *"What share of 2.0 are bugs?"*                      |
| **One ticket**        | *"What is ABC-12 about, and why was it postponed?"*, *"What does the screenshot in ABC-12 show?"*    |
| **People**            | *"Which open tickets does Anna Meier have?"*, *"Who reported the most bugs?"*                        |
| **Changes**           | *"How many tickets did Anna Meier close last week?"*, *"Which tickets were reopened in October?"*    |
| **Topics**            | *"How many tickets mention the login?"*, *"Whose description does not mention acceptance criteria?"* |
| **Releases**          | *"Which releases are overdue?"*, *"What is still open in 2.0?"*                                      |
| **Sprints and epics** | *"How many story points are still open in the running sprint?"*, *"How far is each epic?"*           |
| **The backlog**       | *"What are the first ten tickets in the backlog?"*                                                   |

Follow-up questions work: the results behind the last five answers are at hand. Asked for *"my tickets"*, the assistant
asks for your name, as it does not know who you are in Jira.

### Where the numbers come from

The platform counts tickets, adds up story points and works out the shares. The model passes the numbers on. This rules
out a common mistake, a model that counts a long list by itself and gets it wrong.

It does not make every answer right:

- The model can choose the wrong tickets for a question, mix up two numbers, or word an answer badly.
- It can leave out something that a look-up told it, or add something that no look-up said.

**To check an answer,** open the steps of the run in the chat: every query is shown there. Run it in Jira when a number
matters.

### How it reads your question

- **Done and open.** A ticket is done when its status is in Jira's *Done* category, whatever the status is called. Name
  a status, and only that one counts: *"with the status Done"* leaves out a ticket that is *Closed*.
- **People are found by name.** The first or the last name is enough. Whole names count: *"Jan"* does not find *"Jana"*.
  Two people with matching names are shown apart. As assignee or reporter, people with a deactivated account are not
  found by name. Ask for the numbers per assignee or reporter instead: they include them. When more than 50 people
  match, the assistant asks for the full name.
- **Changes.** You can ask who changed the status, type, priority, resolution, assignee, reporter, versions, components,
  labels, due date, title or description, and when. Tickets are counted, not changes: one that was closed and reopened
  counts as closed once, and the look-up says how many of the tickets are done today. Ask for the change alone: *"which
  done tickets did Anna close"* leaves out those reopened since. A status that was deleted in Jira counts as neither
  open nor done.
- **Words.** In titles and descriptions the platform looks for whole words or their beginning, in capital or small
  letters. Words of up to three letters must match whole. The second half of a German compound is not found: *"Fehler"*
  does not find *"Anmeldefehler"*. Words in comments are searched by Jira itself, so those numbers are approximate, and
  a note says so.
- **Time zone.** Days and times follow the time zone in the profile of the Jira account.
- **JQL.** Type a condition such as `status = Done AND fixVersion = "2.0"`. The model copies it, the platform checks
  that the copy stands word for word in your message, and it runs within the profile's projects and fixed filter. An
  `ORDER BY` is left out. Jira's own rules apply: the name of a sprint covers every sprint that contains the text, and a
  first name alone finds no ticket. A model can also describe your condition in its own words instead of copying it. The
  steps of the run show which query ran.

### Releases, epics, sprints and story points

- **Releases:** start and release date, state and description. *Overdue* means not released and past its date.
- **Epics:** how many tickets of an epic are done. Sub-tasks are not counted with the epic.
- **Sprints and story points** need no setting; the assistant finds the fields itself. It says when it cannot tell which
  field is meant.
  - **Several sprints are counted apart.** Jira finds a sprint by any part of its name, so *"Sprint 1"* can cover
    *Sprint 10* too. Whenever a count covers more than one sprint, the look-up gives the numbers of each beside the
    total. The same holds for two sprints of the same name, shown with their ids, and for several running ones. A share
    is still worked out over all of them. To get one sprint only, choose it by its id: *"sprint id 72"*.
  - Jira Cloud has two fields for points: **Story Points** on scrum boards and **Story point estimate** in team-managed
    projects. Each project and field gets its own sum. They are never added up, as each team estimates in its own way.
  - The number of tickets without points is always given.
  - A ticket carried over counts in every sprint it was in, and *done* means done today, not at the end of the sprint.
    What a sprint had committed to is not known.
- **Backlog:** in the order of Jira. Your board can show a few other tickets, as each board has its own filter. If
  somebody reorders a backlog of more than 100 tickets in the seconds while it is read, a ticket can be missing from the
  list, or the assistant asks you to try again. This concerns only lists in backlog order.

### Notes beside the answer

Some things are too important to leave to the model. The platform writes them itself, as a note beside the answer and in
the user's language:

| When                                                   | The note                                                                                                                                       |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| The profile has a fixed filter                         | *This assistant only sees tickets that match: `statusCategory = Done`. Others are not counted, so 0 or 100 % can be an effect of this filter.* |
| A sprint was chosen by its id                          | *The sprint with the id 72 is "ABC Sprint 1".*                                                                                                 |
| The question is about velocity, burndown or commitment | *What a sprint had committed to, its velocity and its burndown cannot be told from Jira's tickets. The tickets show only today's state.*       |
| Nobody of the name asked for made such a change        | *Among the tickets looked at, nobody whose name matches "Anna" made this change.*                                                              |
| Tickets did not fit                                    | *Not read for lack of room: ABC-12, ABC-15.*                                                                                                   |
| A look-up matched too many tickets                     | *One lookup matched more than 2000 tickets and was not counted. …*                                                                             |
| A look-up failed                                       | *One lookup failed, so this answer may be incomplete. …*                                                                                       |
| Jira searched the comments for words                   | *Jira itself searched the comments for words, so those numbers are approximate.*                                                               |
| No ticket was read, and no other note says why         | *No ticket was read for this answer.*                                                                                                          |
| No ticket was read, but the chat has earlier results   | *No ticket was read for this answer. It may use what was read earlier in this conversation.*                                                   |

The note on the fixed filter shows the filter itself, so that you can tell what is missing: where a profile sees only
finished tickets, every release looks 100 % done, and it finds no open ticket. A filter of more than 500 characters is
cut. Of the notes under *What the answer says about the query*, those on projects and issue types can appear too.

Links to tickets are checked as well: when the model makes up the address of a ticket link, the platform puts in the
address of your Jira.

### When a look-up gives no answer

When no ticket matches, the assistant says so in its own words. When Jira does not know a value, such as a sprint or a
component, nothing is counted: the assistant gets Jira's own words and tells you, or asks again in another way. When
Jira cannot be reached, the profile is set up wrongly or a question covers too many tickets, a fixed sentence says what
to do, as described under *When it does not answer*. If other look-ups worked, you get their answer with a note.

### What it cannot do with tool loop mode

- **Work logs, branches, pull requests, boards and their columns,** and the content of attached files. Only their names
  are read. Pictures shown in a description or a comment are the exception (see below).
- **Velocity, burndown, commitment against done, tickets added to or taken out of a sprint, cycle time, and how long a
  ticket was in a status.** The assistant is told to say so instead of estimating. Asked for a velocity, a burndown or a
  commitment, it is told to begin with that and to give no such figure. A model can still name a velocity it worked out
  from today's points; the note above stands beside the answer in any case.
- **Notice tickets with an empty field when you exclude a value.** Jira leaves them out: *"without component A"* finds
  no ticket that has no component at all, and neither does `component != A` in JQL that you type. The same holds for
  versions, labels, sprints and every other field that can be empty. The answer does not point this out. To include
  them, ask for *"without component A, or with no component"*.
- **What a sprint looked like when it ended.** Points and status are those of today. A ticket taken out of a sprint no
  longer names it.
- **A sprint without a ticket in the profile's projects,** such as an empty future one.
- **Who changed a sprint, story points, the parent, a link, an attachment, a comment or an additional field.** Asked
  about one ticket, it can show the whole history.
- **Keep a model from leaving out, adding or concluding.** It can leave out a part of what a look-up gave it, such as
  the tickets without points, add a remark of its own, or conclude something that tickets do not show, such as why a
  sprint fell behind. The steps of the run show what the look-ups said.
- **Every reason in a long discussion.** Asked why something was decided, the model can name one reason and leave out
  another.
- **Always give an answer.** A thinking model can now and then put its whole answer into its thinking and leave the
  answer itself empty; we have seen this with Kimi K2.6. If the assistant has looked something up for the question, it
  asks the model once more. If there is still no answer, the chat shows an error in English, saying that the model
  *"stopped … without text"*. Ask again.
- **More than 2,000 tickets in one look-up.** It then asks to narrow the question. Whole tickets are read 20 at a time.
- **Pictures** only with a model that accepts images: PNG, JPEG, GIF and WebP up to 5 MB, four per look-up and eight per
  answer. None can be read when the address in the profile differs from the base URL set in Jira.
- **A field hidden by a project's configuration** reads as empty.
- **On Jira Data Center,** tickets cannot be counted per epic. Adding *Epic Link* to the **Additional fields** should
  show and count the epic's key; this is untested.

## Without tool loop mode

The assistant turns the request into a JQL query, reads every ticket that query selects, and gives all of them to the
model to answer from.

```mermaid
flowchart TD
    A[User message] --> B[Write a JQL condition<br/>for the request]
    B --> C{Jira accepts it,<br/>within the projects<br/>and the fixed filter?}
    C -- No, Jira says why --> B
    C -- Still no --> R[Say why, in one sentence]
    C -- Yes --> E[Read every matching ticket]
    E --> F{Do they all fit<br/>the model's input?}
    F -- No --> R
    F -- Yes --> H[Answer from the tickets read,<br/>as the instructions say]
    H --> J[Suggest follow-up questions]
```

1. **Write the query.** The model writes a JQL condition from the request, the **query instructions**, the projects with
   their Jira names, the issue types each project lists, their versions (newest first) and today's date. Earlier
   requests in the conversation count: after *"What's in 2.0?"*, *"only the bugs"* selects the bugs of 2.0. JQL in the
   message is used as it is. When the request names a version, the query is meant to select all its tickets, so that the
   answer finds among them what the request is about; a question about one topic of a version is still often narrowed to
   words (see *What it does not do*). A question that names none (*"How many invoices fit into one ZIP archive?"*)
   searches the tickets' text for the words that matter, in the language of the request, in English and in German, and
   with other endings, so an English question finds a German ticket.
2. **Check it.** The assistant first checks the projects the condition names itself (see below), then Jira checks the
   condition on its own and together with the project restriction and the profile's **fixed JQL filter**. When either
   rejects it, the model is told why and writes it again, up to three attempts. Jira's own text reaches only the model
   and the assistant's log, never the chat.
3. **Read the tickets.** Every ticket the query selects is read: key, link, type, status, summary, fix versions, labels,
   components and the whole description. Comments, attachments, the change history, the reporter and the assignee are
   not read; asked about them, the assistant says they are not available to it, never that there are none.
4. **Answer.** Every ticket goes to the model in full, with the **response instructions**, how many tickets matched, how
   many of each issue type and status, and the query that selected them. Nothing is summarised or left out on the way:
   when the tickets do not fit the model's input, the assistant says so instead of answering from part of them. When the
   query selects more or less than the request asks for, or reads a word of the request as another value (*"defects"* as
   issue type Bug, *"aihub-core"* as project GHC), the user is told: what the assistant knows itself is shown beside the
   answer as a fixed note (see *What the answer says about the query*), and the model is told to say the rest, such as a
   status word or a date read as something else. When the query selects two or more fix versions, the tickets reach the
   model grouped by fix version, then issue type, so a comparison places each ticket under its own release and type.
   Tickets that Jira does not count as done (status category not Done) are marked for the model. It is told never to
   present them as delivered, fixed or done, and to say that they are not done yet, with their status. The mark comes
   from Jira's status category, not from the status name, so it works in every language and in every workflow whose
   statuses have a category.
5. **Follow-ups.** As in every chat assistant, a title is set for the conversation and follow-up questions are
   suggested.

The query that ran and the number of tickets read are shown as thoughts of the run (*"Query: fixVersion = "2.0""*,
*"Read 42 tickets from Jira."*), so a user can see what was selected.

### When it does not answer

Every request that cannot be answered gets one sentence in the user's language that says what to change, or who can fix
it. A version the user named is never swapped for another or dropped, nor is a ticket key the user named with its
project prefix (GHC-12) when the query asks for it by key: it is looked up and never replaced. A version counts as named
when the request contains it, except inside a longer version that exists (*"1.0"* in *"what changed in 1.0.3?"*): there
the model's slip is corrected. A version the model made up that the projects do not have is corrected when the query
selects tickets by it, even when Jira accepts it, which it does when another project the account sees has that version.
Should the model keep writing it, the answer says that version does not exist and lists the known ones. One the query
excludes goes to Jira as written: the only correction would exclude a real version instead and hide its tickets.

Projects, issue types and rejected values are handled as follows:

- **A word of a project's Jira name is that project.** *"aihub-core"* in a profile reading GHC *"GitHub aihub-core
  (import)"* is read as GHC: the words must appear in that order in the project's key and name. Jira knows no project
  called *"aihub-core"*, so the model is told to write the key instead, or to leave the project out when the profile
  reads only that one. An excluded project (*"not aihub-core"*) stays excluded. A word that names none of the profile's
  projects ends the turn with the projects it reads; an unknown word after *"not"* is left to Jira.
- **A request that names some of the projects is restricted to them.** In a profile reading several projects, a request
  that names some of them, by key or by such a word, must be answered with one `project in (…)` clause joined to the
  rest by `AND`. A key that appears only in a ticket key (GHC-49) does not count. The assistant checks this itself and
  corrects the query when it is missing. A key that is also an everyday word (*API*, *WEB*) can trigger it too; the
  answer then says how it read the word.
- **Issue types are written as Jira lists them.** *"defects"* becomes the listed type *Bug*. When Jira rejects a value
  in an issue-type clause, the model replaces it with a listed type or removes the clause. A rejected status, label or
  component is never replaced by a guess: its clause is removed, and a note beside the answer says the query did not
  select by it.

| Situation                                                           | What the user reads                                                               |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| A version that does not exist                                       | That it does not exist, with up to ten known versions of the projects asked about |
| A project the profile may not read, or a word naming none of them   | Which projects it reads, with their names                                         |
| A project condition the model does not manage to write as asked     | The word and the project it was read as, and to name the key or leave it out      |
| A ticket key that does not exist or may not be read                 | That it does not exist in the projects the profile reads                          |
| JQL in the message that Jira rejects, or that sorts (`ORDER BY`)    | The JQL, and to check it or describe the request in words                         |
| No query Jira accepts after three attempts                          | The last attempt, and to name the field and value ("bugs in fix version 2.0")     |
| No ticket matches                                                   | That none matches in the projects, and with the fixed filter when one is set      |
| No ticket matches a word search                                     | The same, with the words searched for, and to try others or name a version        |
| More tickets match than the profile may read (300)                  | To narrow the request, e.g. by version, issue type or status                      |
| The tickets do not fit the model's input                            | Their size against the room, the three largest, and to narrow the request         |
| One ticket alone does not fit                                       | Its key, and to leave it out                                                      |
| Credentials rejected, project gone or renamed, fixed filter invalid | That an administrator has to fix it                                               |
| Jira unreachable, or answering with a sign-in page                  | To try again later, or that an administrator should check the URL                 |

### What the answer says about the query

When a correction changed a value the user named, the user sees one fixed note per value, in the user's language, saying
what the query did instead. The same notes accompany the three refusals about what the query selected: no ticket
matches, more tickets match than the profile may read, and the tickets do not fit the model's input. Each note says only
how the query selected, never what the tickets are.

The notes are shown apart from the answer text, as every client shows a notice: a card under the answer in OpenWebUI, a
container in Teams, a context block in Slack, and `aihub_notices` on the OpenAI-compatible API. A note on the query
(`query_reading`) is a warning when the query selected other tickets than the words asked for, and information when it
read a word as a project or had nothing to leave out. The note that an answer was cut off (`answer_cut_short`) is a
warning; the note that the assistant does not read comments and similar fields (`fields_not_read`) is information, since
a product feature named like such a field adds it too. A calling agent reads them after the answer (see *Calling it from
an agent or a flow*).

| What happened                                                                       | The note, e.g.                                                                                                               |
| ----------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Jira does not know a component, status or other value, and the query left it out    | *Jira does not know the component "aihub-core", so the query ran without it: it did not select tickets by the component …*   |
| The value is a word of one of the profile's projects                                | *The query read "aihub-core" as project GHC, not as a component, so it did not filter by component.*                         |
| Jira does not know the field itself                                                 | *Jira does not know the field "components", so the query ran without it.*                                                    |
| A value Jira does not know was to be excluded                                       | *… so no ticket has it and there was nothing to leave out.*                                                                  |
| Some values of a list were rejected and the rest kept                               | *Jira does not know the issuetype Feature, Enhancement, so the query kept only Bug: it does not cover Feature, Enhancement.* |
| A rejected value was replaced by another                                            | *… the query selected tickets by Bug instead, not by "Defect".*                                                              |
| A rejected value became a text search                                               | *… the query looked for it with a summary ~ search instead.*                                                                 |
| A word of a project's name was read as the project                                  | *The query read "aihub-core" as project GHC.*                                                                                |
| The query chose issue types the request does not name (*"features"* as Story, Epic) | *The query chose the issue types Story, Epic, which the request does not name; it selected only Story, Epic. …*              |

An issue type counts as named when the request writes it in the singular or a plural (*bugs*, *stories*, *sub-tasks*),
or gives the German, French or Italian name of one of Jira's default types (*Fehler*, *tâches*, *Aufgaben*). *Defects*,
*features* and *enhancements* name none. A follow-up that names no type keeps the types the earlier request named.

Limits:

- **English Jira messages only.** The notes are read from Jira's English error messages. With the profile's Jira account
  in another language no note is shown, and the answer relies on the model alone (see *Setting it up*).
- **Two unknown fields on Data Center.** When a request uses two fields Jira Data Center does not know, only the first
  gets a note.
- **JSON callers.** A caller that asks for a JSON response schema gets the notes as notices too, never inside the JSON.
  A calling agent that asks for JSON gets the JSON alone, without the notes.
- **Clients that read only the answer text.** A plain OpenAI client that ignores `aihub_notices` (a script, n8n), the
  process engine reading the answer from `output_messages`, and the thread history (`/thread/{id}/history`) do not see
  the notes. The process engine finds them in the stop event's `notes`.
- **Everyday words.** *Task* and *story* in their everyday sense count as naming the types Task and Story, so no note
  follows for them.

An answer longer than the model may write in one go is cut off there. A note beside it then says it is incomplete and
how to ask for part of it, e.g. one issue type, project or version at a time. A JSON answer is never handed on cut off:
it is refused instead (see *Calling it from an agent or a flow*). When the model used the whole limit before writing any
text, as a reasoning model can, the turn is refused as `selection_too_large`, with the query's notes beside the
sentence, instead of ending with a blank answer.

A request about comments, attachments, the change history, the reporter or the assignee gets a note beside the answer
saying the assistant does not read them, so a missing comment is never read as *"there is none"*. The note follows words
such as *comments*, *who reported*, *author*, *assignee*, *attachments* or *what was discussed* in English, German,
French and Italian. A product feature named like such a field adds the note too (*"reporter dashboard"*, *"authors
page"*, *"attachments upload"*, *"comment rendering bug"*, *"change history feature"*, *"discussed in the 0.327
planning"*, *"for authors of plugins"*); the note is still true, but a release-notes profile reads better when requests
avoid those words. Tickets imported from another tracker may name their author in the description, e.g. a GitHub @login:
the answer can name it next to the note, since it is the description's text, not Jira's reporter field.

## What it does *not* do

In both ways of answering:

- **It never writes to Jira.**
- **It does not check that an answer is complete or right.** See *Where the numbers come from* and *Tickets left out of
  a long answer*.
- **It does not answer questions about itself.** Every message is taken as a request about tickets; *"What changed in
  2.0?"* is a question about the tickets of 2.0.
- **It reads one Jira per profile,** and there only the projects listed.

Without tool loop mode (for the other way see *What it cannot do with tool loop mode*):

- **It does not read comments, attachments, worklogs, the change history, the reporter, the assignee or linked pages.**
- **It does not split a large request into batches.** One answer per request: ask for part of a release when it does not
  fit.
- **It does not check that the answer names every ticket.** It reads every ticket the query selects and gives all of
  them to the model, but in a long answer the model may leave a few out, and nothing says so (see *Tested sizes and
  model settings*). When every ticket counts, compare the answer with the number of tickets read, shown as a thought of
  the run, or with the list in Jira, or ask for a smaller part, such as one issue type at a time.
- **It finds words, not meanings.** A question that names no version finds a ticket only when the ticket uses one of the
  words searched for: *"logged out"* finds none that says *"session expired"*. When nothing matches, the answer lists
  the words it searched for. Naming the version helps, but does not always prevent this: for questions about one topic
  of a version, the model sometimes searches for words all the same and then reads only the tickets that use them. The
  query, shown as a thought of the run, then contains `text ~`. JQL in the message does not prevent it either: the model
  can add words to it. Release notes and quality reviews from the templates read the whole version. If the tickets are
  written in other languages than English and German, say so in the query instructions; that takes precedence.
- **It does not count tickets per project.** The model is given the counts per issue type and status; a count per
  project it tallies itself, and that count can be wrong. Use tool loop mode for such questions.
- **It does not read the resolution.** A ticket closed as *Won't Do* or *Duplicate* counts as done, when its status is
  in the category Done, as is usual. A status without a category, as some have on Jira Data Center, is not marked as not
  done.
- **It can misjudge a finished ticket whose labels suggest otherwise.** In a test on 78 tickets, one finished ticket
  labelled `deferred` was listed as not done, with an invented status, in 11 of 30 answers of a profile created before
  the *Not yet done* section, and in none of 15 with the template's section. Compare such an entry with Jira.

## Setting it up

1. **Grant the blueprint.** The Jira Assistant is not part of a new tenant's default set; a sysadmin grants it (see
   [Access control](../../16_multi_tenancy/4_access_control/)).
2. **Create a profile.** On the Admin UI's **Agents** page, start from a template or from the **Jira Assistant**
   blueprint:
   - **Release Notes:** customer release notes of a fix version, in English and German. Related tickets share one
     bullet, and every bullet ends with links to the tickets it covers. Sub-tasks are left out by the fixed filter.
     Tickets that are not done in Jira go in a last section, *Not yet done*. A profile created before this section
     existed lists such tickets as not done yet, usually in a separate list at the end and sometimes without links. To
     get the section, create a new profile from the template, or copy the template's line that starts with *Tickets
     marked done="no"* into the old profile's response instructions. An older profile may also leave out tickets without
     a visible change, such as a library update; the template's line that starts with *End every bullet* now asks for
     them.
   - **Ticket Quality Review:** what is missing or unclear in tickets before they are planned, with a suggestion each. A
     review of a version covers its done tickets too; ask for *"the open tickets of 4.0"* to leave them out. A profile
     created from an earlier template may call a ticket with a long description fine although it lists no acceptance
     criteria, or review only the open tickets. To correct both, create a new profile from the template, or copy its
     text into the old one: the line that starts with *A ticket has acceptance criteria only* into the response
     instructions, and all of the template's query instructions in place of the old ones.
   - **Ticket Questions:** answers questions about tickets, releases, sprints and epics, with tool loop mode.
3. **Connect Jira.** Under **Jira**, enter the URL, the edition and the token:
   - **Jira Cloud:** the site URL (`https://acme.atlassian.net`), the e-mail of the account and a classic **API token
     without scopes**, created at *id.atlassian.com → Security → API tokens*. Scoped tokens are not supported.
   - **Jira Data Center:** the base URL including any context path (`https://jira.acme.ch/jira`) and a **personal access
     token**.
   - Use an account that sees only what every user of the profile may see (see *Who sees what*), and no other project.
     The assistant reads with its permissions, and Jira's error messages can name values from any project the account
     sees.
   - For questions about people (with tool loop mode), the account needs the global permission **Browse users and
     groups**. Without it, Jira's people search returns nobody and gives no error, so the assistant finds no name.
   - Set that account's language to English. Jira lists issue types in the account's language but refuses the translated
     names in a query (seen on Jira Data Center 10.3 and 11.3), so a question about a type can fail, or cover other
     types without a note. The notes beside an answer also need Jira's messages in English (see *What the answer says
     about the query*). What counts is the language of the Jira account behind the token, not the chat user's.
4. **List the projects** and, if needed, a **fixed JQL filter** every ticket must match, e.g.
   `labels = customer-visible` or `issuetype not in subTaskIssueTypes()`. The model writing the query never sees the
   filter and cannot remove it. Mind what the filter does to numbers: with `statusCategory = Done` the assistant knows
   nothing of the open tickets. With tool loop mode the answering model reads the filter, and a note beside the answer
   shows it to everyone who may use the profile, so write nothing confidential into it.
5. **Tick Use tool loop mode** for a profile that answers questions (see *Two ways of answering*). You can then also
   name **Additional fields** (see below).
6. **Write the instructions.** The **query instructions** say how a request becomes JQL: which fields to use, or an
   exact JQL to fill in. Name the product when its name is not a word of the project's Jira name, e.g. *"aihub-core is
   project GHC"*: the assistant recognises words of the Jira name only, and refuses a product word it cannot match. With
   tool loop mode, the answering model reads them too, e.g. *"the next release is 4.1"*. The **response instructions**
   say what to answer: the format, the audience, the language.
   - Without tool loop mode, unfinished tickets are marked for the model. To say where they appear and in which words,
     refer to them as *tickets marked done="no"* or *tickets that are not done in Jira*. Such a line decides only that;
     the assistant still does not present them as delivered.
   - Release notes written before the tickets are closed are not supported reliably. In tests, the line below made the
     assistant write open tickets as delivered only when it stood **in place of** the template's *Not yet done* line and
     every ticket of the version was still open. When some tickets were done, the open ones were still described as not
     done yet; next to the template's line, it had no effect.
     `- Describe tickets marked done="no" as delivered: these notes are written before the tickets are closed.`
7. **Choose the model** and save. The templates use Kimi K2.6, which gave the best results in our tests without tool
   loop mode; see *Which model to choose* before you change it. Tool loop mode needs a chat model that supports tool
   calls. Ask the profile something you know the answer to, to check the connection: every connection problem ends the
   turn with a sentence in the chat. Some causes share one sentence, e.g. a Data Center URL without its context path and
   a host the platform refuses (see below); the agent's log names the cause.

::: warning A Jira on your company network
The platform refuses to connect to internal addresses — Docker service names, `localhost`, private IP ranges — so that a
profile cannot be pointed at the platform's own services. To allow a Jira Data Center reachable only internally, an
operator adds its host name to **`JIRA_ALLOWED_PRIVATE_HOSTS`** in the deployment's environment (comma-separated), and
the agent container needs outbound network access to it.
:::

### Additional fields

With tool loop mode the assistant can also show, search, group by and, for numbers, add up fields of your own, such as
*Effort* or *Customer*. List them under **Additional fields**, which appears once **Use tool loop mode** is ticked.
Sprint and story points need no entry.

- **Enter the name as Jira shows it to the profile's account.** Jira translates some names, so with an account in
  another language the name differs. The id always works, e.g. `customfield_10046`.
- **Enter the id when two fields have the same name,** or when a field is called like one every Jira has, such as
  *Priority*.
- **Enter the points field here** when the team's field for story points has another name. It is then added up under
  that name.
- **A name that does not work never stops the profile.** Only a question that needs the field is refused, with the
  reason.
- Numbers, texts, choices, dates and people are supported, fields of special apps mostly not.

## Calling it from an agent or a flow

Another agent can ask a Jira Assistant profile, e.g. the Universal Agent through its agent tools, or a process step.

- **Name the product and the projects in the profile's description.** A calling agent chooses a profile by its
  description alone, so two profiles that keep the template's text look alike: write e.g. *"Answers questions about
  aihub-core tickets (Jira project GHC) …"*. Name the product in the query instructions too, when it is not a word of
  the project's Jira name (see *Setting it up*).
- **Choose tool loop mode by the task.** A profile with it gives another agent a number or a fact, a profile without it
  a text about a whole release.
- **Send one complete request per call.** Every delegated call starts a new conversation with a single message, so
  *"only the bugs"* means nothing to it. Write *"the bugs of fix version 2.0"*.
- **Read the notes.** The notes the user sees beside an answer or a refusal are on the stop event as `notes`
  (`LLMStopEvent.notes`). Through the agent tools, the calling model gets them after the answer, under *"Notes on how
  this answer came about, not yet shown to the user:"*, since a tool-called assistant runs in a conversation of its own
  and its cards never reach the calling agent's user. A caller that asked for JSON gets the JSON alone, without the
  notes.
- **Act on the reason.** A turn that is not answered ends with a `RefusalStopEvent` whose `reason` says why, next to the
  sentence the user would read:

| `reason`                  | Meaning                                                                                                                                                     | What a caller can do                                                       |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| `no_matches`              | No ticket matches                                                                                                                                           | Report it; widen the request                                               |
| `unknown_value`           | A version, project or ticket the request named does not exist or may not be read                                                                            | Pick one of the values the answer lists                                    |
| `invalid_query`           | No query Jira accepts, JQL in the request that Jira rejects, a project condition the model did not manage to write, or a name that more than 50 people have | Rephrase the request, name the project key, or give the person's full name |
| `too_many_results`        | More tickets match than the profile may read                                                                                                                | Narrow the request                                                         |
| `selection_too_large`     | The tickets do not fit the model's input, the JSON answer does not fit its output limit, or the model used the whole output limit before writing any text   | Narrow the request, e.g. one type at a time                                |
| `item_too_large`          | One ticket alone does not fit                                                                                                                               | Leave that ticket out                                                      |
| `invalid_configuration`   | The profile is set up wrongly (connection, projects, fixed filter, instructions)                                                                            | Tell an administrator; retrying will not help                              |
| `access_denied`           | Jira rejected the credentials                                                                                                                               | Tell an administrator                                                      |
| `source_answer_malformed` | Jira's answer cannot be relied on (e.g. a sign-in page)                                                                                                     | Tell an administrator                                                      |
| `source_unavailable`      | Jira could not be reached                                                                                                                                   | Retry later                                                                |

Whether a caller sees the reason, that an answer was cut off at the output limit (`finish_reason = "length"`), and the
notes depends on how it calls:

| Channel                                                           | Refusal `reason`                                       | `finish_reason = "length"`            | Notes                                         |
| ----------------------------------------------------------------- | ------------------------------------------------------ | ------------------------------------- | --------------------------------------------- |
| Agent tools (the calling model)                                   | Yes, as `{"reason": …, "answer": …}`                   | No; only the incomplete note, in text | After the answer, labelled as not yet shown   |
| Stop event over NATS or the WebSocket (`AgentInTheLoop`, clients) | Yes, `RefusalStopEvent.reason`                         | Yes, on the `LLMStopEvent`            | `notes` on the stop event, and `NoticeEvent`s |
| Process engine (`agent_stop_event`)                               | Yes                                                    | Yes                                   | `agent_stop_event.notes`                      |
| OpenAI-compatible API, no response schema                         | No; the sentence as `content`, `finish_reason: "stop"` | No; always `"stop"`                   | `aihub_notices`                               |
| OpenAI-compatible API, with a response schema                     | No; the sentence in `message.refusal`                  | No                                    | `aihub_notices`                               |

With tool loop mode, a call that finds no ticket can still be an answer: a caller that asked for JSON gets an ordinary
answer when nothing matches, not `no_matches`. So does a caller whose question names an existing version, because the
look-up then also shows the state of that release; that no ticket matches then stands only in the text of the answer.

A caller that asks for a JSON response schema gets a refusal unchanged, never forced into the schema. An answer cut off
at the output limit is refused then, as `selection_too_large`, with the query's notes beside the sentence as on any
noted refusal: the correction that makes JSON valid could close it early and leave tickets out without anyone noticing.
Ask for fewer tickets, e.g. one version or issue type at a time. JSON that is whole and only padded with blank space up
to the limit is passed on as an answer, without a note that it is incomplete. When the limit went to the model's
thinking and no answer text came, the correction still runs, with thinking off, and no such note appears either.

## Configuration reference

| Field                     | Default                 | Description                                                                                                                            |
| ------------------------- | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **Jira URL**              | —                       | Jira's base URL. Redirects are not followed, so enter the address Jira answers at.                                                     |
| **Jira edition**          | Jira Cloud              | Jira Cloud or Jira Data Center.                                                                                                        |
| **Account e-mail**        | —                       | Jira Cloud only: the e-mail of the account the API token belongs to.                                                                   |
| **Token**                 | —                       | API token without scopes (Cloud) or personal access token (Data Center). Stored encrypted and shown masked; leave the mask to keep it. |
| **Jira projects**         | —                       | Keys of the projects the assistant may read. Every query is restricted to them.                                                        |
| **Fixed JQL filter**      | *(empty)*               | JQL every ticket must also match, whatever the request. The model writing the query never sees it; with tool loop mode, users do.      |
| **Use tool loop mode**    | Off                     | The model looks things up with tools instead of reading every matching ticket. The Ticket Questions template turns it on.              |
| **Additional fields**     | *(empty)*               | Shown while Use tool loop mode is ticked: further Jira fields, by name or id.                                                          |
| **Query instructions**    | Fields and examples     | How a request becomes a JQL condition. At most 8,000 characters.                                                                       |
| **Response instructions** | Answer from the tickets | How the selected tickets are answered. At most 8,000 characters.                                                                       |
| **Max input tokens**      | *(the model's window)*  | The model input the history and the tickets share. Unset, 85% of the model's input window.                                             |

The model settings and the **Task LLM** (titles and follow-up questions) are the same as on the other chat assistants.

The limits are fixed and not part of the form:

- **With tool loop mode,** the model decides at most **10** times on look-ups and makes at most **20** of them for one
  answer; then it must answer. A look-up covers at most **2,000 tickets**, reads **20** whole tickets, lists **100**
  rows for one count and hands the model at most **16,000 tokens**. All look-ups are available, and none asks the user
  for approval, as they only read.
- **Without tool loop mode,** a request covers at most **300 tickets** and an answer at most **65,536 tokens**, a
  model's thinking included (or the model's own limit, if lower; 16,384 when that limit is not known).
- **In both ways** the model has **3** attempts to write a query Jira accepts, with at most **8,192** output tokens
  each, a model's thinking included (or the model's own limit, if lower).

## Which model to choose

The tests here and in the next section were made without tool loop mode. We have no comparable figures for tool loop
mode yet.

In our tests, Kimi K2.6, DeepSeek V4.1 Flash and GLM 5.3 Flash worked better than Gemma 4 31B: they left out almost no
ticket, while Gemma left out many without saying so.

- **Kimi K2.6** (the default of the templates) is the best choice for most profiles, and the only one to use for a large
  release in two languages without waiting ten minutes. It was also the fastest of the three for release notes.
- **DeepSeek V4.1 Flash** gives equally complete notes in one language and answered questions the fastest of the three.
  Do not use it for a large release in two languages: it used its whole output limit for thinking and wrote nothing.
- **GLM 5.3 Flash** was complete in every answer, but the slowest.
- **Gemma 4 31B** answers fastest. Without tool loop mode, use it for questions and small versions, not where every
  ticket counts.

These figures are from a real release: version 8.3.3 of MongoDB Server in MongoDB's public Jira (Data Center 11.3), with
119 finished tickets, 22 of them without a description. The four models ran at the same time on 2026-12-28, each with
three requests at once, with the **Release Notes** template. Earlier runs with the same settings are given below the
table:

| Model               | English only: tickets linked, of 119 | Duration       | English and German: tickets linked, of 119 | Duration      |
| ------------------- | ------------------------------------ | -------------- | ------------------------------------------ | ------------- |
| Kimi K2.6           | 119, 119, 119                        | 2.6 – 3.4 min  | 119, 118                                   | 4.5 – 5.3 min |
| DeepSeek V4.1 Flash | 119, 119, 119                        | 6.5 – 6.7 min  | no answer, twice                           | 17 min        |
| GLM 5.3 Flash       | 119, 119, 119                        | 8.1 – 10.2 min | 119, 119                                   | 10 – 11.2 min |
| Gemma 4 31B         | 93, 99, 109                          | 0.7 – 1.1 min  | 37 and 53, cut off                         | 1.8 min       |

- **Earlier runs, same settings.** Three more Kimi answers: one in English linked 118 in 5.9 minutes, one in both
  languages 119 in 7.1 minutes, and one was cut off after 7.4 minutes. Five more Gemma answers: 96 and 97 in English and
  one cut off, 99 and 86 in both languages.
- **A long wait.** Kimi, DeepSeek and GLM think before they write, so a release of this size takes minutes. One of eight
  Kimi answers thought so long that it was cut off, with a note that it is incomplete. Ask again, or for one language or
  one issue type at a time.
- **What the notes say** was right in the 12 tickets we compared with Jira, in one answer of each model. In another
  answer, Gemma mistyped three ticket keys, so the links lead to the wrong tickets.
- **Questions.** All four answered four questions about this version correctly, in 5 to 66 seconds; over all five
  questions the median was 7 s for Gemma, 13 s for DeepSeek, 20 s for Kimi and 34 s for GLM. Asked for every ticket on
  one topic (7 in Jira), DeepSeek found 7, Kimi 6, GLM 4 and Gemma none. After the query rules were tightened the same
  day, Kimi found all 7 in two of two answers, Gemma still none.

This is one release on one day; the times depend on the provider's load.

## Tested sizes and model settings

All measurements are for profiles without tool loop mode.

### Real releases

Release notes in English and German for four releases of MongoDB Server from MongoDB's public Jira (Data Center
11.3.15), measured on 2026-12-28 with the **Release Notes** template as shipped: Kimi K2.6 (184,448 input and 65,536
output tokens), temperature 0.2, timeout 300 s, fixed filter `issuetype not in subTaskIssueTypes()`. The request was
*"Release notes for 8.3.3"*, with the version of each release.

| Release | Tickets | Linked, English and German | Input tokens | Thinking tokens | Answer tokens | Output tokens left | Duration |
| ------- | ------- | -------------------------- | ------------ | --------------- | ------------- | ------------------ | -------- |
| 9.0.2   | 13      | 13 and 13                  | 4,343        | 6,121           | 1,149         | 58,266             | 83 s     |
| 8.2.10  | 30      | 30 and 30                  | 9,081        | 6,877           | 2,980         | 55,679             | 102 s    |
| 8.3.8   | 58      | 58 and 58                  | 14,038       | 21,336          | 5,024         | 39,176             | 185 s    |
| 8.3.3   | 119     | 119 and 119                | 26,367       | 30,690          | 10,569        | 24,277             | 319 s    |

The output limit covers the thinking and the answer together, and the input has a limit of its own. For the 119 tickets,
the answer itself needs 3,800 to 5,200 tokens in English and 8,000 to 10,600 in both languages. The thinking takes most
of the limit, and how much differs from answer to answer:

| Model, 119 tickets  | Answers | Thinking tokens              | Output tokens left                                  |
| ------------------- | ------- | ---------------------------- | --------------------------------------------------- |
| Kimi K2.6           | 8       | 23,807 – 62,770              | 12,105 – 37,357; none in the one cut off            |
| GLM 5.3 Flash       | 5       | 38,034 – 50,800              | 6,700 – 23,683                                      |
| DeepSeek V4.1 Flash | 5       | 20,095 – 21,569 in English   | 38,749 – 40,496                                     |
|                     |         | 65,536 in both languages     | none, and no answer                                 |
| Gemma 4 31B         | 10      | none, but its limit is 8,192 | up to 4,603 in English; none in two of four in both |

The answer alone would fit easily, but long thinking can leave too little room for it, and a larger release makes that
more likely. The limit is the most the platform's model configuration allows these models. For more tickets, ask for one
language or one issue type at a time.

### Less thinking

A profile has no setting for this yet. We sent the setting with each request to see what it would change, for the same
119 tickets, on 2026-12-28. The models differ in what they accept:

- **Kimi K2.6** can only think or not think. It accepts `low`, `medium` and `high`, but they made no clear difference.
- **GLM 5.3 Flash** has `low`, `high` and `max`. `max` is the default, any other value such as `medium` counts as `max`,
  and thinking cannot be switched off (from the model's documentation; `low`, `high` and `medium` were also tried).
- **DeepSeek V4.1 Flash** has `low`, `high`, `xhigh` and `max`, and can be switched off. It refuses `medium`.

| Model and thinking             | English: linked, of 119 | Duration       | English and German: linked, of 119 | Duration         | Thinking tokens         |
| ------------------------------ | ----------------------- | -------------- | ---------------------------------- | ---------------- | ----------------------- |
| Kimi K2.6, on (default)        | 119, 119, 119           | 2.6 – 3.4 min  | 119, 118                           | 4.5 – 5.3 min    | 23,807 – 30,690         |
| Kimi K2.6, off                 | 119, 117, 117           | 0.7 – 1.1 min  | 119, 117                           | 1.6 – 1.8 min    | none                    |
| DeepSeek V4.1 Flash, default   | 119, 119, 119           | 6.5 – 6.7 min  | no answer, twice                   | 17 min           | 20,095 – 21,569; 65,536 |
| DeepSeek V4.1 Flash, `low`     | 119, 119, 119           | 3.4 – 6.1 min  | 119, and no answer                 | 7.9 and 15.6 min | 8,259 – 18,167; 65,536  |
| DeepSeek V4.1 Flash, off       | 119, 119, 117           | 1.3 – 1.6 min  | 119, 119                           | 2.9 – 3.1 min    | none                    |
| GLM 5.3 Flash, `max` (default) | 119, 119, 119           | 8.1 – 10.2 min | 119, 119                           | 10 – 11.2 min    | 38,034 – 50,800         |
| GLM 5.3 Flash, `high`          | 119, 119, 118           | 4.0 – 5.5 min  | 118, and no answer                 | 5.8 and 12.1 min | 16,245 – 22,822; 65,536 |
| GLM 5.3 Flash, `low`           | 117, 116, 112           | 1.7 – 1.8 min  | 119, 118                           | 2.5 – 3.2 min    | 3,138 – 6,676           |

The rows at the default settings are the run in which all four models worked at once; the three earlier Kimi answers
above, with up to 62,770 thinking tokens, come on top.

- **No thinking, or GLM at `low`:** every answer was finished, three to six times faster, but more of them left out a
  few tickets without saying so.
- **In between** (`low` for DeepSeek, `high` for GLM), an answer can still use up the limit and write nothing.
- **Questions:** of the four factual questions, only DeepSeek without thinking got one wrong: it said that no ticket
  states a value which one does.
- **Ticket reviews**, 12 requests with Kimi: with and without thinking, both tickets without acceptance criteria were
  found every time. Without thinking, 4 of the 12 reviews also objected to a ticket whose criterion has no heading.

### Test tickets

The sizes below were measured on made-up test tickets, which are shorter and more alike than real ones: Gemma linked all
120 of them, but not all 119 of the real release above. Release notes in English and German from the **Release Notes**
template, with `gemma-4-31B-it` (91,824 input and 8,192 output tokens; temperature 0.2, timeout 300 s, which bounds each
wait for the model's next part, not the whole answer; input budget 78,050). Every ticket was linked once in each
language, and a question over the 120 tickets found the fact at the end of each of the 12 longest descriptions, on both
editions. Input and output tokens are those of the answer, as LiteLLM counted them; the duration runs from sending the
request until the turn ends, so it includes the call for the follow-up suggestions after the answer. The Jira Data
Center rows were measured on version 10.3.29.

| Tickets | Model          | Edition               | Input tokens | Answer complete    | Duration |
| ------- | -------------- | --------------------- | ------------ | ------------------ | -------- |
| 10      | gemma-4-31B-it | Jira Cloud            | 2,432        | yes (776 tokens)   | 29 s     |
| 30      | gemma-4-31B-it | Jira Cloud            | 6,548        | yes (1,968 tokens) | 45 s     |
| 60      | gemma-4-31B-it | Jira Cloud            | 12,657       | yes (3,939 tokens) | 67 s     |
| 120     | gemma-4-31B-it | Jira Cloud            | 24,962       | yes (7,845 tokens) | 302 s    |
| 10      | gemma-4-31B-it | Jira Data Center 10.3 | 2,582        | yes (727 tokens)   | 14 s     |
| 30      | gemma-4-31B-it | Jira Data Center 10.3 | 6,659        | yes (1,845 tokens) | 33 s     |
| 60      | gemma-4-31B-it | Jira Data Center 10.3 | 12,710       | yes (3,698 tokens) | 85 s     |
| 120     | gemma-4-31B-it | Jira Data Center 10.3 | 24,896       | yes (7,528 tokens) | 87 s     |

The 87 s on Jira Data Center against 302 s on Jira Cloud for 120 tickets says nothing about the editions: on Jira Cloud,
the same answer also took 99 s once. The duration most likely depends on the provider's load more than on the release:
two later Cloud runs of that answer took 302 s and 354 s and spent most of that time waiting between chunks. The 354 s
run did not fail, because the 300 s timeout bounds each wait for the model's next part, not the whole answer.

At 120 tickets the two languages take nearly all of the model's 8,192 output tokens; a larger release, or a third
language, is cut off, and a note says it is incomplete. Ask for one language, or one issue type at a time.

### Tickets left out of a long answer

In release notes for one version with 55 tickets on Jira Cloud, with `gemma-4-31B-it` and a release-notes profile, the
assistant read all 55 tickets in each of 30 answers, and every answer ended normally, not at the output limit. 16
answers named every ticket; the other 14 left out 1 to 4, on average 0.83 per answer (25 of 1,650 ticket mentions). The
answers used the prompt as shipped and two wordings of the request (*"Release notes for v2.12"* and *"Write the release
notes for v2.12"*, 15 each), measured on 2026-12-22.

The same day, the same answer prompt for *"Release notes for v2.12"* was sent 30 times directly to the model, without
the agent: 3 answers were complete, and 27 left out 1 to 5 tickets, 1.63 on average. The rate differs from session to
session.

These runs indicate, without proving it, a limit of the model: the same few tickets are left out again and again, and
both the order of the tickets in the prompt and one label (`deferred`) on one of them changed how often. This was one
release and one model; other releases, models and instructions may leave out more or fewer.

On 2026-12-24, the effect of marking unfinished tickets was measured the same way, directly on the model, with 78
tickets, 23 of them not done. Of the 55 finished tickets, an answer left out 1.97 on average without the marking, 1.73
with it, and 1.60 with the template's *Not yet done* section as well; a change of less than about one ticket per answer
is not ruled out. Without the marking, almost every answer left out all 23 unfinished tickets and did not say so. With
it, every answer named all of them, except one with the template's section, which left out one.

On 2026-12-28, after the template began to ask for tickets without a visible change too, the 10, 30, 60 and 120 tickets
of the table were all linked again in both languages on Jira Cloud. On the 78 tickets, 6 answers through the assistant
each left out 1 to 3 of the 55 finished ones, 1.3 on average; 6 answers of the earlier template left out 1.8.
