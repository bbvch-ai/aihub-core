---
title: Reading Jira from an Agent
description: Let an agent query Jira Cloud or Jira Data Center for tickets with JQL, with descriptions as readable text.
---

# Reading Jira from an Agent

An agent that acts on live Jira data, such as one answering questions about a fix version, queries Jira directly. Core
ships a read-only Jira client for this. It works the same against Jira Cloud and Jira Data Center 10.3 and 11.3, and it
reads no agent configuration itself: your agent embeds a connection config and passes it in.

## The connection config

`JiraConnectionConfig` is a `StepConfig`, so the dispatcher injects it into any step that declares it as a parameter.

| Field         | Purpose                                                                                   |
| ------------- | ----------------------------------------------------------------------------------------- |
| `base_url`    | Where Jira is, e.g. `https://acme.atlassian.net` or `https://jira.acme.ch/jira`.          |
| `deployment`  | `cloud` or `data_center`. Decides how the agent signs in and how results are paged.       |
| `email`       | Jira Cloud only: the account the API token belongs to.                                    |
| `api_token`   | A Jira Cloud API token without scopes, or a Jira Data Center personal access token.       |
| `max_tickets` | Fixed by the deployment (1,000): a search matching more fails instead of being cut short. |

The token is a password field. Everyone who can use the agent reads what this account can read, so give the agent a
dedicated read-only Jira user account that can see only the projects it needs. Jira's answers to an invalid query can
tell whether a version or a field exists in any project the account can see, so an account limited to the agent's
projects also limits what those answers reveal. Creating the tokens is described for the
[Jira knowledge source](../../../2_platform/8_knowledges/#jira-issues); the same tokens work here.

## Finding tickets in a step

Add the config to your agent config, then call `JiraTicketSearch.find_tickets` in a step. It returns every matching
ticket, following Jira's paging to the end, sorted by project and number.

```python
from swiss_ai_hub.core.jira import JiraConnectionConfig, JiraJql, JiraTicketSearch


class TicketAgentConfig(AgentConfig):
    jira: JiraConnectionConfig


class TicketAgent(Agent):
    @step()
    async def collect_tickets(self, event: VersionRequestedEvent, jira: JiraConnectionConfig) -> TicketsFoundEvent:
        projects = ["ENG", "SD"]
        versions = [v for v in await JiraTicketSearch.find_versions(jira, projects) if v.name == event.version]
        tickets = await JiraTicketSearch.find_tickets(
            jira, projects, clauses=['issuetype != "Sub-task"', JiraJql.fix_version_clause(versions)]
        )
        return TicketsFoundEvent(keys=[ticket.key for ticket in tickets])
```

`find_versions` lists every version of the projects (name, released, archived, release date), so the agent can tell a
version Jira knows from a typo before it searches. A version belongs to one project: two projects can each have a
"2.4.0". `fix_version_clause` matches the versions by id, which covers both and needs no quoting.

Each clause is put in parentheses and joined with `AND` after the project restriction, so an `OR` inside one cannot
reach other projects. Any other value that comes from a chat message must go through `JiraJql.string_literal()`. Pasted
into the query unquoted, `2.4" OR project = HR` would read another project.

## Clauses a model writes

Parentheses alone do not keep a whole clause in place. The clause `issuetype = Bug) OR (labels = internal` closes the
parentheses put around it, and the combined query is valid JQL that reads every project. So each clause is validated on
its own before the clauses are validated combined:

1. `JiraJql.structure_problems` checks each clause locally, outside its quoted strings (`\` escapes the next character
   everywhere): parentheses must balance, every string must close, and `ORDER BY` is refused, because the search sets
   the order itself.
2. Jira validates each clause alone. Cloud is asked one query per `POST /rest/api/3/jql/parse?validation=strict`
   request, since Jira documents neither the order of its answers nor that it echoes a query unchanged. Data Center
   counts each query with `search?maxResults=0` and answers 400 for an invalid one.
3. Jira validates the combined query.

`JiraInvalidQueryError.clause_index` names the first clause that failed, by its index in the `clauses` you passed, at
the first stage that failed. It is `None` when only the combination fails. Pass an administrator's filter first and a
model's condition second, and index 0 is a configuration problem while index 1 is the model's to correct. Each search
also refuses a ticket from a project outside the restriction (`JiraMalformedAnswerError`).

To validate and correct a clause in a loop, open one session. It signs in and checks the projects once, and it remembers
the clauses Jira already accepted, so a correction only asks Jira about the clause that changed:

```python
async with JiraTicketSearch.session(jira, projects) as session:
    versions = await session.versions()
    jql = await session.check([admin_filter, condition])  # validates, never searches
    tickets = await session.tickets([admin_filter, condition])
```

The session keeps the project keys as `session.projects`, in the order of the restriction, and each project as Jira
describes it as `session.project_details`: a `JiraProject` with `key`, `name` (e.g. *GitHub aihub-core (import)*) and
`issue_types`, the issue type names the project lists. A project answer without issue types, as an older Data Center may
give, lists none. Both come from the visibility check the session makes anyway, so they cost no request. Give a model
the names to recognise a project the user names by a word of it, and the issue types to write a type as Jira lists it.
The issue type names come in the language of the Jira account behind the token: Data Center's JQL refuses a translated
name (*Aufgabe*) and takes the type's id or its original name (*Task*), so use an account set to English.

A `JiraTicket` carries `key`, `url`, `project`, `issue_type`, `status`, `summary`, `description`, `labels`, `components`
and `fix_versions`. The description is markdown converted from the HTML Jira renders, so headings, lists, tables and
code blocks survive and no rich-text JSON reaches the model. Reporter and assignee are not read.

## Errors

Every failure is a `JiraError` with an English message that never contains the token or the query. Catch the subclasses
to tell your user what went wrong in their language:

| Error                      | Raised when                                                                                     |
| -------------------------- | ----------------------------------------------------------------------------------------------- |
| `JiraConfigurationError`   | A value is missing, the URL points inside the platform, or no Jira REST API answers at the URL. |
| `JiraAuthenticationError`  | Jira refuses the credentials.                                                                   |
| `JiraProjectNotFoundError` | A project does not exist, the account cannot see it, or it was renamed (`renamed_to`).          |
| `JiraInvalidQueryError`    | The JQL is invalid, e.g. an unknown field or fix version; `problems` holds Jira's own words.    |
| `JiraMalformedAnswerError` | Jira answers in a shape its API does not promise, or returns a ticket outside the projects.     |
| `JiraTooManyTicketsError`  | More tickets match than `max_tickets`.                                                          |
| `JiraRequestError`         | Any other error answer from Jira.                                                               |

The checks run before the search, in that order. This matters because Jira Cloud answers an invalid query, and both
editions answer a project the account cannot see, with zero tickets rather than an error, which would otherwise look
like a release without tickets. For the same reason a validation answer is read strictly: a Cloud answer without one
result per query, or a Data Center count that is not a number, raises `JiraMalformedAnswerError` instead of passing for
a valid query. Jira's own words in `problems` can name values in any project the account sees; show them to the model
that wrote the clause or log them, not to the chat.

## Deployment notes

- **Network**: an agent container needs the `egress` network to reach Jira.
- **Internal Jira**: URLs that point inside the platform (Docker service names, `localhost`, private addresses) are
  refused, because an agent administrator sets the URL. An operator allows a Jira reachable only on the company network
  with `JIRA_ALLOWED_PRIVATE_HOSTS` (comma-separated host names) on the agent's container.
- **Rate limits**: throttling (429) and gateway errors are retried a few times, honouring `Retry-After`; a wait longer
  than 30 seconds fails at once.
- **Cloud tokens**: scoped API tokens and service accounts are not supported yet, because they only answer at
  Atlassian's API gateway instead of the site URL.
