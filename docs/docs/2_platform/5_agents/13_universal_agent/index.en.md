---
title: Universal Agent
description: One assistant that decides for itself whether to search your knowledge, read attached files or recall memory, and keeps going until it can answer.
---

# Universal Agent

::: info Enterprise feature
The Universal Agent is part of bbv AI Hub Enterprise. Running it needs a bbv AI Hub Enterprise License; see
[LICENSES.md](https://github.com/bbvch-ai/aihub-core/blob/main/LICENSES.md).
:::

The **Universal Agent** works the way people expect a modern assistant to work. Instead of following a fixed sequence of
steps, it looks at each message and decides for itself what it needs: search your company's knowledge, read a file the
user attached, recall what it remembers about the user, or answer straight away. It keeps going, one tool after another,
until it can answer.

Every other agent on the platform follows a fixed workflow, so an admin picks the right one per use case and users have
to know which assistant to ask. A Universal Agent profile is configured once with the knowledge it may search, and users
ask it anything.

::: tip When to reach for this agent
Use the Universal Agent as a general assistant that combines your knowledge, the user's attachments and memory in one
conversation. When a use case needs a guaranteed, auditable sequence of steps — always retrieving from the same
collections, checking grounding before answering, escalating to an expert — use the dedicated blueprints such as the
[Document Intelligence Assistant](../5_document_intelligence_assistant/). They stay the predictable option.
:::

## What it does

```mermaid
flowchart LR
    A[User message] --> B[Prepare the<br/>conversation]
    B --> C{Model decides}
    C -->|needs a tool| D[Run the tool]
    D --> C
    C -->|can answer| E[Stream the answer]
```

1. **Prepare the conversation.** The agent's built-in instructions on using its tools, today's date and the
   [country the deployment serves](../../3_deployment_guide/8_web_search/#date-and-country), then your profile's own
   instructions, are put at the front of the conversation, and the history is trimmed to the input budget.
2. **Decide and use tools.** The model chooses which tools to call, the platform runs them and hands the results back,
   and the model decides again. It can call several independent tools in one round.
3. **Answer.** When the model has what it needs, its reply streams to the user with citations to the documents it used.

Nothing is loaded into the prompt in advance: a question that needs no lookup is answered directly, and one that needs
three lookups gets three.

### The tools

| Tool                         | What it does                                                                                                                                                                                                                                                                                                                                                                                                                                                                            | Offered when                                                                                                |
| ---------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| **Search our knowledge**     | Searches the knowledge collections the profile allows, reranks the results and returns the best sections with ids to cite. The user's own `#` references are offered too. Only collections the asking user may read are ever searched.                                                                                                                                                                                                                                                  | The profile lists collections, or allows every collection the user can read.                                |
| **Read attached files**      | Reads the files attached to the conversation. The model sees which files are attached and reads the ones it needs; a file too long to read whole returns the sections most relevant to what the model is looking for.                                                                                                                                                                                                                                                                   | The user attached a document (images reach the model directly).                                             |
| **Recall memory**            | Searches what is remembered about the user and the organisation: preferences, facts and decisions from earlier conversations.                                                                                                                                                                                                                                                                                                                                                           | User or organisation memory is enabled on the profile.                                                      |
| **Code sandbox**             | Runs commands and reads and writes files in the user's own code sandbox, in a folder per conversation that holds the conversation's attached files, and unpacks attached zip and 7z archives there. A file the agent shows the user, such as a chart or a spreadsheet, is attached to the answer and stays downloadable.                                                                                                                                                                | The user switched on **Code Interpreter** in the chat.                                                      |
| **My files**                 | Lists and reads the user's own files in [My Files](../../10_chat_ui/14_my_files/): their uploads, chat attachments and files agents made for them. Read-only.                                                                                                                                                                                                                                                                                                                           | The user switched on **My Files** in the chat.                                                              |
| **Read linked web pages**    | Reads the web pages the user linked in the message or attached with `#`, and only those: a call naming any other address is refused, so an instruction hidden in a page or file cannot send the conversation elsewhere. See [Linked web pages](../../10_chat_ui/15_linked_web_pages/).                                                                                                                                                                                                  | **Read Linked Web Pages** is on in the profile and the message links a page.                                |
| **Search the web**           | Searches the web through [Staan](../../3_deployment_guide/8_web_search/#staan-as-the-agents-search-provider) where the deployment has a key, else through the platform's own SearXNG. Reads the best hits whole and keeps matching passages or the search engine's snippet of the rest, all cited as sources. The model searches only when it decides the answer needs it. See [Web search](../../10_chat_ui/5_websearch/).                                                             | **Web Search** is on in the profile and the user switched on **Web Search** in the chat.                    |
| **Knowledge documents**      | Lists the documents of the knowledge collections by path, finds every document whose text contains an exact term or pattern, ranks the documents by meaning to find those written in other words or another language, and reads a whole document a part at a time. Unlike the knowledge search, it finds every match, not the most similar passages. It never leaves the profile's collections or its document path filter.                                                             | **Work on Whole Documents** is on in the profile.                                                           |
| **Copy knowledge documents** | Copies knowledge documents into the conversation's folder in the code sandbox, so code can work on them: the original file, for example to calculate over every sheet of a workbook, or its text, to compare the wording of a whole folder. It copies only documents the assistant may read for this user. See [Copies of knowledge documents](#copies-of-knowledge-documents).                                                                                                         | **Work on Whole Documents** is on in the profile and the user switched on **Code Interpreter** in the chat. |
| **Extract a table**          | Collects records from many documents into one table, each row naming its file, as the [Knowledge Extraction Agent](../14_knowledge_extraction_agent/) does. The model passes the whole request in words, which is read the same way as the Knowledge Extraction Agent reads a message; the user sees the table directly, with its summary, and the model describes it. With **Confirm the Request Before Reading** on, asks the user to confirm every new extraction in a request form. | **Work on Whole Documents** is on in the profile.                                                           |

More tools follow as the platform adds them: web search and image generation each add their tool to this agent.

Every tool call shows in the chat: the knowledge search and the files appear as sources, each call as a collapsible
block with what the tool returned, and the agent trace records each step.

### Staying within the model's context

Long conversations with many tool results can outgrow what the model can read. Before each decision, the agent checks
the size and, when needed, condenses the oldest material first: earlier tool results are summarised to what matters for
the question, then the conversation before the question becomes one summary. The chat shows a short status when this
happens. The current question and the latest results are never summarised; only when the latest results alone are too
large are they cut to fit, marked as cut. When even the question and the tools' descriptions do not fit, the agent
answers without its tools.

### Limits and approvals

A profile bounds how many decisions and tool calls one answer may take. At the limit, the agent answers with what it has
found and says that it stopped early. Any tool can be set to need the user's approval before it runs — every time, once
per answer, or once per conversation. The approval question shows the call's input exactly as the model wrote it; a long
command scrolls in its own box.

::: warning Keep approvals on for running commands
Running a command, typing into one, writing a file and editing one need approval on every call by default. Relaxing that
for a profile lets the model run whatever an attached file tells it to: a README inside an attached zip that asked for a
script to be run was followed in testing, although the agent's instructions forbid it. The approval is the safeguard;
the instructions are not.
:::

## What it does *not* do

- **It is not a fixed workflow.** The model decides which tools to use, so two similar questions may take different
  paths. For a guaranteed sequence, use the dedicated blueprints.
- **It does not replace the Document Intelligence Assistant's retrieval.** Its knowledge search is simpler: each
  database is searched with the embedding model it was indexed with and the results are reranked together, without the
  Document Intelligence Assistant's per-retriever tuning or grounding check.
- **It never reads what the user may not.** Collections the asking user cannot read are not offered, even when the
  profile lists them or the profile allows "every collection".
- **Its code sandbox is shared hardware.** Each user's sandbox home is separate, but all users share one container, so
  it is not a hard boundary between users; see [Coding](../../10_chat_ui/6_coding/).
- **No tools from external systems yet.** MCP tool servers are a planned follow-up; use the MCP Tool Agent for those
  today.

## Setting it up

1. **Check the blueprint is granted.** The Universal Agent is part of a new tenant's default set. Tenants configured
   before it was, and deployments that set their own `AIHUB_TENANT_DEFAULT_ACCESS_AGENT_CLASSES`, need a sysadmin to
   grant it (see [Access control](../../16_multi_tenancy/4_access_control/)).
2. **Create a profile.** In **Admin > Agents > Blueprints**, select **Universal Agent** and click **Create Profile**.
   Give it an Agent ID, a name, a description and an icon.
3. **Write the instructions.** Describe what this assistant is for and how it should answer. They are added after the
   built-in instructions on using tools, so you do not need to explain the tools.
4. **Choose the knowledge.** Under **Knowledge Tool**, either list the databases and collections it may search, or turn
   on **Search all collections the user has access to**.
5. **Choose the model.** Pick a chat model that supports tool calls. The **Task LLM** condenses long conversations and
   writes titles and follow-up questions, so a smaller model is fine there.
6. **Review the limits and approvals** under **Tools**, then save.

## Configuration reference

### Behaviour

| Field                    | Default            | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ------------------------ | ------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Instructions**         | *(empty)*          | What this assistant is for and how it should answer, added after the built-in instructions.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| **Maximum Input Tokens** | Model window (85%) | The input budget. The conversation is trimmed and, inside the tool loop, condensed to fit it. Optional. Unticked by default: the agent fills about 85% of the selected chat model's input window, which is shown in the disabled field (e.g. 78,050 for gemma on Infomaniak) and follows the model when you switch models. The 15% margin allows for differences between the token counter and the model's tokenizer. Tick **Set your own input limit** to set a lower limit and cut cost: minimum 1,024, maximum that same 85% figure, which the hint under the field names next to the model's full window; a higher value is blocked in the form and rejected by the API. Profiles that stored a limit above that figure have it unset automatically when the platform is upgraded. |

### Knowledge Tool

| Field                                             | Default | Description                                                                                                                                                                                                                                                             |
| ------------------------------------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Search all collections the user has access to** | Off     | On: search every collection the user has access to and ignore the list. Off: search only the listed collections the user has access to. Collections the user picks with `#` in the chat are always added, if they have access. Runs without a user always use the list. |
| **Collections**                                   | —       | Databases the model may search, each whole or narrowed to some of its collections.                                                                                                                                                                                      |

Under **Knowledge Search**, **Documents per Database** and the **Reranking Model** set how the search ranks what it
finds. Each document contributes at most as many sections as the reranker keeps, so one long document cannot crowd out
the others. To read a file by its name ("read test 1"), turn on **Work on Whole Documents**: the assistant then reads
the document itself.

### Tools

| Field                  | Default | Description                                                                                           |
| ---------------------- | ------- | ----------------------------------------------------------------------------------------------------- |
| **Maximum Decisions**  | `10`    | How often the model may choose tools before it must answer.                                           |
| **Maximum Tool Calls** | `20`    | How many tool calls one answer may make in total.                                                     |
| **Disable Tools**      | Off     | Turn on to withhold some tools; the Disabled Tools picker appears only while it is on.                |
| **Disabled Tools**     | —       | Tools this profile never offers, while Disable Tools is on.                                           |
| **Approvals**          | —       | Tools whose calls the user must approve first: every call, once per answer, or once per conversation. |

### Knowledge Documents

| Field                       | Default   | Description                                                                                                       |
| --------------------------- | --------- | ----------------------------------------------------------------------------------------------------------------- |
| **Work on Whole Documents** | Off       | Offer the document tools and table extraction. Profiles saved before these tools existed keep them off.           |
| **Document Path Filter**    | *(empty)* | Only documents whose path matches this pattern, e.g. `invoices/**`. It limits the document tools, not the search. |

A period in a request (*"list the invoices of 2025"*) is matched against the dates in the documents' paths, not taken as
a folder. The list leaves out the documents whose path dates them outside the period and says how many, and it keeps the
ones without a date in their path, which the assistant names apart. To list one folder only, write it as a path, such as
`invoices/2025`. How dates in paths are read is described under
[Periods and dates in paths](../14_knowledge_extraction_agent/#periods-and-dates-in-paths).

In databases that record [document types and attributes](../../8_knowledges/3_document_types/), a request can also name
a kind of document or a recorded value: *"which contracts do we have with Hooli?"* lists the contracts recorded with
Hooli as a party, whatever their files are called. A period then counts against the document's recorded date as well.
Documents without a recorded type or value, or of a closely related type (an invoice when you ask for offers), are kept
and marked as unknown, after the ones that match; the assistant reads them to tell, or names them apart as unconfirmed.
When no document matches, the assistant is told so and how many were left out. In databases where no document has a
recorded type, the assistant is told that too and searches by text or by meaning instead.

### Copies of knowledge documents

With **Work on Whole Documents** on in the profile and **Code Interpreter** on in the chat, the assistant can copy
knowledge documents into its code sandbox and run code on them. If Code Interpreter is off, it asks the user to switch
it on.

- **What is copied.** The original file, its text as a Markdown file, or both. Records of structured sources, such as
  Jira tickets, have no original file, so only their text can be copied.
- **Where the copies are.** In the conversation's folder under `copies/knowledge/`, with the same path as in their
  collection. A notice under the answer names the documents, and the user finds the copies in
  [My Files](../../10_chat_ui/14_my_files/).
- **How many.** One call copies at most 50 documents and 200 MB in total, and no file over 100 MB. The assistant is told
  what was left out, so it can say so.
- **When the sandbox is almost full.** All users share its disk space. A document that would take up the last fifth of
  it, or the last gigabyte of a large disk, is not copied, and the assistant says so. Deleting files that are no longer
  needed makes room again.
- **When a document changes.** The next time it is copied, the copy is replaced. A copy that the user or the code edited
  is kept.
- **Access.** Every call checks the user's access again. A copy made earlier stays in the user's files, also after they
  lost access to the document.

### Table Extraction

| Field                                  | Default    | Description                                                                              |
| -------------------------------------- | ---------- | ---------------------------------------------------------------------------------------- |
| **Extraction Model**                   | main model | The model that reads each document and extracts its rows.                                |
| **Confirm the Request Before Reading** | off        | Ask the user to confirm each new extraction in a form, and a sample above 100 documents. |
| **Most Documents per Table**           | `1000`     | Above it nothing is read, and the answer says how to narrow the request.                 |
| **Longest Fully Read Document**        | `500000`   | Longer documents (in characters) are read in their relevant parts, marked as such.       |
| **Model Calls at Once**                | `12`       | Extraction calls one agent instance makes at the same time.                              |

Extraction behaves as in the [Knowledge Extraction Agent](../14_knowledge_extraction_agent/), and reads the request the
same way. The model passes the whole request in words, such as *"Collection Finance: invoices from Hooli dated 2025,
only hardware lines; columns: invoice number, date, item, amount"*. The same reading step as the Knowledge Extraction
Agent's turns it into the places, the kind of document, the period, the condition on whole documents, the condition on
rows and the columns, so a request gets the same criteria through either agent. Every document in scope at the places it
names is read; no search decides which documents count, so the model does not need to find or select them first. One
answer extracts every selected document, the chat shows the first 100 rows and the whole table is a CSV file attached to
the answer (a download link through the API). The summary starts with the request as understood, so a misreading shows.
By default the extraction runs without a question; a selection above **Most Documents per Table** is not read, and the
model is told how to narrow it. The same holds when another agent asks this one, whatever the profile says.

To ask a Knowledge Extraction Agent profile instead, such as one per purpose for invoices and one for contracts, the
model sees that profile's name and description only. Describe there what the profile reads, naming its collections; see
[Asked by the Universal Agent](../14_knowledge_extraction_agent/#asked-by-the-universal-agent).

Two settings of the profile's **Agents** tool say how long the assistant waits for an agent it asks:

| Field                            | Default | Description                                                                                            |
| -------------------------------- | ------- | ------------------------------------------------------------------------------------------------------ |
| **Wait for an Answer (Seconds)** | `180`   | How long the agent may show no progress. Each document it finishes, for example, starts the wait anew. |
| **Longest Wait (Minutes)**       | `10`    | How long the assistant waits in total, however much progress the agent shows.                          |

When a wait ends without an answer, the assistant says which agent did not finish and what helps. An agent that reads
many hundreds of documents can need more than 10 minutes: raise **Longest Wait**, or **Model Calls at Once** in that
agent's profile.

With **Table Extraction > Confirm the Request Before Reading** on, a selection of more than 100 documents first gets a
sample, and the model asks the user before it extracts them all; an answer that showed a sample extracts nothing more,
so the user always confirms after seeing it. Before a new extraction runs, the user confirms it in the same
[request form](../14_knowledge_extraction_agent/#the-request-form) as the Knowledge Extraction Agent's, in four parts
filled in from the request as read: **Location**, **Document Condition** with the period in words, **Filter Condition**
and **Values to extract**. In OpenWebUI it is a dialog; every other client shows it as a chat message, which the next
message answers. A *yes* runs the extraction and a *no* tells the model the user declined. Choosing *Every document* as
the Document Condition, or typing *Document Condition: Every document*, drops the period with it. Anything else the user
writes, such as *Document Condition: dated 2024*, is read once more and extracted without a second form; a reply that
does not change the table request goes back to the model. A correction changes only this table: the assistant goes on
with the corrected table, still answers the rest of the message, and follows any other wish written into the form, such
as a total per supplier. Confirming a sample is not asked again.

A folder the user writes under Location is read as written. When the Document Condition still names another period, such
as the folder `invoices/2024` next to a period of 2025, the two exclude each other and nothing is read; change the
Document Condition as well.

The form replaces the yes/no approval, so **Extract a table** needs no approval by default (*never*); a profile that
sets one asks for it as well. The **Workplace Assistant** template keeps the document tools off: it is the general
everyday assistant, its users rarely need a table across many documents, and fewer tools keep its choice of tool
reliable.

The **General Assistant** template is the one every new tenant gets as its
[default assistant](../../16_multi_tenancy/2_creating_tenants/#the-default-assistant). It searches every knowledge
collection the user can read, reads attached files, searches the web when the user switches on Web Search for a chat,
and reads the pages a message links. Memories, the document and table tools and asking other agents are off. It uses
`text-generation/Kimi-K2.6` to answer and `text-generation/gemma-4-31B-it` as the task model.

Memory and attached-file settings are the same as on the other chat agents; see [Memory](../../15_memory/).
