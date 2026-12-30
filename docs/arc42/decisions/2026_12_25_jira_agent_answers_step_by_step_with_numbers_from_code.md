# The Jira Agent Answers Questions Step by Step, With Numbers From Code

## Context

ADR `2026_12_17_jira_agent_validates_model_written_jql_alone_and_refuses_oversized_selections` gave the Jira Assistant
one way to answer: the model writes one JQL condition, every selected ticket is read whole, and the model writes the
answer. This fits release notes and quality reviews, which need every ticket. It does not fit questions:

- **The model counted.** Asked how many tickets are open per project, it tallied a long list by itself and often got it
  wrong. Nothing in the answer showed it.
- **One query was not enough.** "Which topic has the most bugs?" needs a look at the titles first and a count after it.
- **Much was out of reach.** Comments, history, people, dates, linked tickets, pictures, sprints and story points were
  not read. Reading them for every ticket would leave room for only a few.

## Decision Drivers

- *No wrong number*: a missing answer is better than a wrong one that looks right.
- *The scope stays closed*: the permitted projects and the fixed filter hold for every look-up, as before.
- *Nothing left out in silence*: what was not loaded, not read or not shown is named.
- *Release notes and reviews stay as they are*: their prompts were measured, and small changes made the model leave
  tickets out.
- *No new infrastructure*: the platform already has a tool loop, notices and refusal reasons.

## Decision

**1. A profile chooses between two ways of answering.** The checkbox **Use tool loop mode**
(`JiraAgentConfig.use_tool_loop`, off by default) turns on the flow with tools. Step preconditions choose the flow.
Stored profiles have no value and keep today's flow. The Ticket Questions template has it ticked. The limits of the loop
are fixed in code and not part of the form, so an administrator decides one thing only: 10 decisions, 20 calls, 16,000
tokens per result, every tool offered, none asking for approval.

**2. Three read-only tools on the platform's `ToolLoop`.** `find_tickets` lists, `count_tickets` counts and never shows
a ticket, `read_tickets` reads single tickets. The model says in plain words which tickets it means, and the existing
`JiraQueryWriter` turns that into JQL. Its checks and the combination with the projects and the filter apply here too.

**3. Code works out every number.** Totals, groups, shares, differences and sums of points come from the tools as
finished text. The model passes them on.

- What a number does not cover stands beside it: tickets without a value, tickets that count in several groups, sums
  that must not be added up.
- A share is refused when the condition already settles it, e.g. the share of bugs among bugs.
- A count says how many are done and how many are not, without a percentage, whatever the condition or the fixed filter
  selects by.
- With a fixed filter, one sentence stands above every count and list for the model, and one beside the answer for the
  user. Both show the filter and say that other tickets are not counted, so that 0 or 100 % can come from it. Everyone
  who may use the profile can therefore read the filter. What the filter does to a number, e.g. "100 % done" where only
  finished tickets are visible, is not worked out: that took code in most classes for a rare profile.
- When a value that a number needs cannot be read, the call fails. There is never a partial number.

**4. Only the needed fields are loaded, and others are named.** The arguments of the tool decide which fields Jira is
asked for, never the model directly. A ticket knows which fields were loaded, and reading another one is an error, so
"not loaded" can never be shown or counted as "empty". `read_tickets` says what it did not load, e.g. "25 comments not
loaded".

**5. Code tells the user what they must know.** The model tends to leave warnings out. So `JiraLoopNotices` shows them
as notices (ADR `2026_12_18_notices_shown_apart_from_the_answer`), beside an answer and a refusal alike: a fixed filter,
a question for velocity, burndown or commitment, a name nobody has, tickets that did not fit, a look-up that failed or
was too large, an answer without any look-up. `JiraLoopEnding` decides from the recorded calls whether the turn is an
answer or a refusal, not from the model's words. It uses the existing refusal reasons.

**6. JQL typed by the user runs as it was typed.** The model copies it into an argument of the tool, and code checks
that the copy stands word for word in a message of the user, as the flow without tool loop mode does. It runs within the
scope, and what Jira makes of it holds. An earlier version hid the JQL from the model behind a placeholder, because the
model sometimes described it in its own words. This took much code, also in the shared displayer, for a rare case.

**7. The permissions of the Jira account decide what can be read, comments included.** The sync pipeline leaves
restricted comments out, because its result is a knowledge base with access rules of its own. Here everybody who may use
the profile sees what the account sees, and the form and the docs say so. The assistant does not know who asks:
functions such as `currentUser()` are refused, and "my tickets" ends with a question for the name.

**8. Tickets outside the scope are named, never opened.** Links, parents and sub-tasks are shown with key, title, status
and type, as Jira embeds them in a readable ticket. Reading one goes through the scope check like any other key.

**9. Names are matched in code.** Jira answers a condition on an unknown name with no ticket and no error. So the model
passes names of people and words in titles as arguments, and code compares them. An assignee or reporter is looked up in
Jira's people search, and the tickets are selected by the id of the account. The search needs the permission *Browse
users and groups* and leaves out deactivated accounts. Reading the names from the tickets would find these too, but took
several searches per question. Who changed a ticket is read from its history. Jira finds a sprint by any part of its
name, so *Sprint 1* counts *Sprint 10* too. The condition is not changed; a count that covers more than one sprint also
gives the numbers of each. If Jira does not know a value or a field, the look-up ends with Jira's own words. The
condition is not written again, as its number could then be over other tickets than asked. Only words in comments are
left to Jira's own search, and the result calls them approximate.

**10. Earlier results come back only within the same scope.** The tool loop keeps results per thread for the next turns.
A profile now adds a fingerprint of the site, the account, the projects, the fixed filter and the additional fields
(`ToolLoop.EARLIER_TURNS_SCOPE_KEY`). After a change to one of them, earlier results are not put back in front of the
model.

**11. Links to tickets are corrected while the answer streams.** A `/browse/KEY` address that stands in no text the
model saw gets the address of the profile's Jira (`ToolLoop.TICKET_SITE_KEY`). Agents that do not set the key are not
affected.

**12. Sprint and story points are found in Jira's field list.** They need no setting. Administrators name further
fields, and conditions use the id of such a field, since its name depends on the account's language. A field that cannot
be used, or a field list that cannot be read, stops only the calls that need it.

**13. The model's thinking goes back to it within one answer.** Kimi K2.6 now and then put its whole answer into its
thinking when its earlier thinking was missing. The shared tool loop therefore keeps the thinking with the tool calls
(`Message.reasoning_content`) and sends back what the same model returned in the same run, never a blank value and never
for a later question; when the user corrects the request in a form, the thinking up to there is dropped. When the
conversation outgrows the prompt, the thinking before the latest round goes first, before any result is summarised. The
thinking is stored in the loop's events and traces, and is not shown in the chat. If an answer still comes back empty
after a look-up, the Jira agent asks once more, without tools and with thinking off.

Rejected:

- **A second blueprint.** The connection, the scope and the query writer are the same, and there are many blueprints
  already.
- **Replacing the old flow.** Release notes and reviews need every ticket in full.
- **Structured filters instead of plain words** in the tools. That would be a second copy of the query writer's checks.
- **Asking Jira's boards** for sprints and the backlog. The ticket already names its sprints, a board belongs to one
  team, and its filter can reach outside the scope.
- **A warning in the chat for a number without a source.** It would also appear on correct answers.

## Consequences

Positive:

- Questions that need several look-ups get one answer, and counts, shares and sums no longer depend on the model.
- Selections of up to 2,000 tickets can be counted, against 300 that can be read at once.
- Profiles for release notes and reviews behave as before. Two things change for them: the versions listed for an
  unknown version are now those of the projects asked about, and writing a query may use 8,192 output tokens instead of
  4,096.

Trade-offs:

- **The model can still be wrong.** It chooses the look-ups and words the answer. It can select the wrong tickets, mix
  up two numbers or leave something out.
- **More can be seen.** Restricted comments, history and names reach the chat if the account may read them. The choice
  of the account is now a decision about access.
- **More is stored.** Tool results with ticket text, comments and history are kept with the thread's data and in its
  events, as for every agent with tools. Deleting a ticket in Jira does not remove them there.
- **Pictures go to the profile's model unmasked.** The platform's anonymisation covers text only.
- **More requests and model calls per answer.** The model decides several times, and each look-up is a query of its own.
- **Reports over time are out of reach**: velocity, burndown, commitment, time in a status. Jira's tickets tell only
  today's state of points and sprints. The prompt tells the model to say so instead of estimating. When the message has
  a word for velocity, burndown or commitment, it also tells the model to begin with that, and code adds a note. A model
  can still state such a figure above it.
- **Excluding a value follows Jira.** For `!=`, `not in` and `NOT`, Jira leaves out tickets where the field is empty, so
  "without component A" finds no ticket that has no component at all. The query runs as the model wrote it, and the
  answer does not point this out. A check that sent such queries back was tried and taken out again: the query is the
  one asked for, the behaviour is Jira's, and the user docs name it as a limit.
- **The deployment's answer limit does not apply.** `max_answer_tokens` holds only without tool loop mode; with it, the
  model's own output limit does.
- **Two flows to maintain** in one agent. They share the connection, the scope, the query writer and the notices.
- **Jira Data Center was only tested with a simulated Jira** for tool loop mode. Tickets cannot be grouped by epic
  there, as the epic is not the parent.

Amends `2026_12_17_jira_agent_validates_model_written_jql_alone_and_refuses_oversized_selections`: its decision 3 (every
ticket goes to the model whole) and the list of unread fields hold without tool loop mode only. Its decisions 1, 2, 4
and 5 hold for both ways, with two exceptions when a look-up with tool loop mode finds nothing: a caller that asks for
JSON gets an answer, not `no_matches`, and so does everybody whose look-up also showed the state of a release.
