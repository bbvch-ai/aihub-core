"""An in-memory Jira answering the REST calls ``JiraClient`` makes, as Jira Cloud or Jira Data Center does.

It is served through ``httpx.MockTransport`` on the very client ``JiraClient.connect`` builds, so retries, auth and
error handling run as in production. Retry waits are recorded instead of slept.
"""

import asyncio
import itertools
import json
import re
import socket
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from swiss_ai_hub.core.jira.jira_sprint import JiraSprint

PUBLIC_ADDRESS = "93.184.216.34"
_PROJECTS = re.compile(r'project (?:in \(([^)]*)\)|= "([A-Z][A-Z0-9_]*)")')
_FIX_VERSION = re.compile(r'fixVersion = "((?:[^"\\]|\\.)*)"')
_PROJECT_PATH = re.compile(r"/rest/api/2/project/([^/]+)$")
_VERSIONS_PATH = re.compile(r"/rest/api/2/project/([^/]+)/versions$")
_ISSUE_PATH = re.compile(r"/rest/api/2/issue/([^/]+)$")
_FIX_VERSION_IDS = re.compile(r"fixVersion in \(([\d,\s]+)\)")
_COMMENTS_PATH = re.compile(r"/rest/api/2/issue/([^/]+)/comment$")
_CLOUD_CONTENT_PATH = re.compile(r"/rest/api/2/attachment/content/(\d+)$")
_DATA_CENTER_CONTENT_PATH = re.compile(r"/secure/attachment/(\d+)/")
_STRING = r'"(?:[^"\\]|\\.)*"'
_LISTED = rf"\(({_STRING}(?:, {_STRING})*)\)"
_KEYS = re.compile(rf"\bkey in {_LISTED}")
_PARENTS = re.compile(rf"\bparent in {_LISTED}")
_PEOPLE = re.compile(rf"\b(assignee|reporter) (not in|in) {_LISTED}")
_COMMENT_TEXT = re.compile(rf"\bcomment ~ ({_STRING})")
_VALUE = rf"(?:{_STRING}|'(?:[^'\\]|\\.)*'|(?!(?:empty|null)\b)[\w-]+(?!\())"
_SPRINTS = (
    r"(?:\bsprint\b|\"sprint\"|{field})\s*"
    rf"(?:(!=|=)\s*({_VALUE})|(not\s+in|in)\s*\(\s*({_VALUE}(?:\s*,\s*{_VALUE})*)\s*\))"
)
_CHOICE = re.compile(rf"{_STRING}|(\bOR\b|\bNOT\b(?!\s+in\b))", re.IGNORECASE)
_EMBEDDED_COMMENTS = 20
_STATUSES = [
    ("1", "To Do", "new"),
    ("3", "In Progress", "indeterminate"),
    ("10001", "Done", "done"),
    ("10002", "Closed", "done"),
    ("10003", "Won't do", "done"),
]
_CATEGORY_NAMES = {"new": "To Do", "indeterminate": "In Progress", "done": "Done"}
_LABEL = re.compile(r'AND \(labels = "?([\w-]+)"?\)')

Queued = tuple[int, dict[str, Any] | bytes, dict[str, str]] | type[httpx.TransportError]


class FakeJira:
    """Issues in id order; it pages its answers in ``page_size`` items whatever was asked for, as Jira Cloud does when
    the requested fields are large."""

    def __init__(self, deployment: str = "cloud", site: str = "https://acme.atlassian.net", page_size: int = 2):
        self.deployment = deployment
        self.site = site
        self.page_size = page_size
        self.issues: list[dict[str, Any]] = []
        self.requests: list[httpx.Request] = []
        self.waits: list[float] = []
        self.queued: list[Queued] = []
        self.projects: set[str] = set()
        self.versions: dict[str, list[dict[str, Any]]] = {}
        self.renamed_projects: dict[str, str] = {}
        self.project_names: dict[str, str] = {}
        self.issue_types: dict[str, list[str] | None] = {}
        self.unknown_jql_fields: set[str] = set()
        self.stuck_page_tokens = False
        self.empty_first_page = False
        self.withheld_page_token = False
        self.overcount = 0
        self.backlog: list[str] = []
        self.has_backlog_order = True
        self.fields: list[dict[str, Any]] = [
            {"id": "summary", "name": "Summary", "custom": False, "clauseNames": ["summary"]},
            {"id": "issuekey", "name": "Key", "custom": False, "clauseNames": ["id", "issue", "issuekey", "key"]},
        ]
        self.leaked_issue: dict[str, Any] | None = None
        self.parse_answer_override: Callable[[list[str]], Any] | None = None
        self.dc_validation_body: dict[str, Any] | None = None
        self.validated: list[str] = []
        self.account: dict[str, Any] = {
            "accountId": "bot-1",
            "name": "bot",
            "key": "JIRAUSER10001",
            "displayName": "Release Bot",
            "timeZone": "Europe/Zurich",
        }
        self.statuses: list[dict[str, Any]] = [
            {"id": status_id, "name": name, "statusCategory": {"key": key, "name": _CATEGORY_NAMES[key]}}
            for status_id, name, key in _STATUSES
        ]
        self.comments: dict[str, list[dict[str, Any]]] = {}
        self.histories: dict[str, list[dict[str, Any]]] = {}
        self.history_items_per_page = 100
        self.history_entries_in_a_search = 100
        self.history_entries_of_an_issue = 100
        self.files: dict[str, tuple[bytes, str]] = {}
        self.people: list[dict[str, Any]] = []
        """Accounts beside those of assignees and reporters; one with ``active`` false is never found."""
        self.sprints_without_tickets: list[dict[str, Any] | str] = []
        self._ids = itertools.count(10001)
        self._version_ids = itertools.count(20001)

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Also answers DNS for the host check with a public address, so no test resolves a real name."""
        real_client = httpx.AsyncClient
        real_sleep = asyncio.sleep
        transport = httpx.MockTransport(self.handle)

        async def recorded_sleep(seconds: float) -> None:
            self.waits.append(seconds)
            await real_sleep(0)

        monkeypatch.setattr(
            "swiss_ai_hub.core.jira.jira_client.httpx.AsyncClient",
            lambda **kwargs: real_client(transport=transport, **kwargs),
        )
        monkeypatch.setattr("swiss_ai_hub.core.jira.jira_client.asyncio.sleep", recorded_sleep)
        monkeypatch.setattr(
            "swiss_ai_hub.core.network.public_host_guard.socket.getaddrinfo",
            lambda host, port, **_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_ADDRESS, port))],
        )

    def add_issue(self, key: str, **fields: Any) -> dict[str, Any]:
        """A status given by name alone gets the id and category of the list, as Jira always sends them."""
        issue_id = str(next(self._ids))
        people = {field: self._person(fields[field]) for field in ("assignee", "reporter") if field in fields}
        fields |= people
        fields["status"] = self._listed_status(fields.get("status", {"name": "To Do"}))
        hit = {
            "id": issue_id,
            "key": key,
            "self": f"{self.site}/rest/api/2/issue/{issue_id}",
            "fields": {
                "summary": f"Summary of {key}",
                "issuetype": {"name": "Story"},
                "labels": [],
                "components": [],
                "fixVersions": [],
                "description": f"h2. Raw wiki text of {key}",
                **fields,
            },
            "renderedFields": {"description": f"<h2>Description</h2><p>Rendered text of {key}</p>"},
        }
        self.projects.add(key.rsplit("-", 1)[0])
        self.issues.append(hit)
        return hit

    def add_comment(
        self, key: str, text: str, created: str = "2026-07-01T08:00:00.000+0000", author: Any = None, **more: Any
    ) -> dict[str, Any]:
        """The newest last, as Jira lists them; ``html`` in ``more`` replaces what is rendered from the text."""
        comment = {
            "id": str(next(self._ids)),
            "author": self._person(author),
            "created": created,
            "body": text,
            "renderedBody": more.pop("html", f"<p>{text}</p>"),
            **more,
        }
        self.comments.setdefault(key, []).append(comment)
        return comment

    def add_change(self, key: str, created: str, author: Any, *items: tuple[str, str, str]) -> dict[str, Any]:
        """One history entry; each item is Jira's name of the field, the old and the new text. A status also gets the
        ids of the list."""
        entry = {
            "id": str(next(self._ids)),
            "author": self._person(author),
            "created": created,
            "items": [self._history_item(*item) for item in items],
        }
        self.histories.setdefault(key, []).append(entry)
        return entry

    def add_attachment(self, key: str, filename: str, content: bytes = b"PNG", mime_type: str = "image/png") -> str:
        """The id of a file attached to an issue that exists."""
        attachment_id = str(next(self._ids))
        self.files[attachment_id] = (content, mime_type)
        self.hit_of(key)["fields"].setdefault("attachment", []).append(
            {
                "id": attachment_id,
                "filename": filename,
                "mimeType": mime_type,
                "size": len(content),
                "content": f"{self.site}/secure/attachment/{attachment_id}/{filename}",
            }
        )
        return attachment_id

    def picture_source(self, attachment_id: str) -> str:
        """The src Jira renders for a picture in a text."""
        if self.deployment == "cloud":
            return f"/rest/api/3/attachment/content/{attachment_id}"
        return f"{self.site}/secure/thumbnail/{attachment_id}/_thumb_{attachment_id}.png"

    def hit_of(self, key: str) -> dict[str, Any]:
        return next(hit for hit in self.issues if hit["key"] == key)

    def embedded(self, key: str) -> dict[str, Any]:
        """An issue as Jira embeds it in another one, e.g. as its parent or in a link."""
        hit = self.hit_of(key)
        embedded = {name: hit["fields"][name] for name in ("summary", "status", "issuetype")}
        return {"id": hit["id"], "key": key, "self": hit["self"], "fields": embedded}

    def _person(self, person: dict[str, Any] | None) -> dict[str, Any] | None:
        """Without the other edition's ids, so a test can give both: Cloud knows no username, Data Center no account
        id."""
        foreign = ("name", "key") if self.deployment == "cloud" else ("accountId",)
        return person and {name: value for name, value in person.items() if name not in foreign}

    def _listed_status(self, status: dict[str, Any]) -> dict[str, Any]:
        listed = {known["name"]: known for known in self.statuses}
        return status if "id" in status or "statusCategory" in status else {**listed.get(status["name"], {}), **status}

    def _history_item(self, field: str, old: str, new: str) -> dict[str, Any]:
        """Data Center gives no field id."""
        id_of = {status["name"]: status["id"] for status in self.statuses} if field == "status" else {}
        item = {
            "field": field,
            "fieldtype": "jira",
            "from": id_of.get(old),
            "fromString": old or None,
            "to": id_of.get(new),
            "toString": new or None,
        }
        if self.deployment == "cloud":
            item["fieldId"] = {"Fix Version": "fixVersions", "Component": "components"}.get(field, field)
        return item

    def add_version(
        self,
        project: str,
        name: str,
        released: bool = False,
        archived: bool = False,
        release_date: str | None = None,
        **more: Any,
    ) -> dict[str, Any]:
        """A version of a project; pass the returned entry in an issue's ``fixVersions`` to put the issue in it."""
        version = {
            "id": str(next(self._version_ids)),
            "name": name,
            "released": released,
            "archived": archived,
            "self": f"{self.site}/rest/api/2/version/{name}",
            **more,
        }
        if release_date:
            version["releaseDate"] = release_date
        self.projects.add(project)
        self.versions.setdefault(project, []).append(version)
        return version

    def add_custom_field(
        self,
        number: int,
        name: str,
        made_by: str,
        value_type: str,
        items: str | None = None,
        *,
        shown_as: str | None = None,
        searchable: bool = True,
        project: str | None = None,
    ) -> str:
        """The id to give values under. ``shown_as`` is the name in the account's language; only Cloud also gives the
        stored one apart, and the project a field belongs to."""
        field_id = f"customfield_{number}"
        schema = {"type": value_type, "custom": made_by, "customId": number} | ({"items": items} if items else {})
        field: dict[str, Any] = {
            "id": field_id,
            "name": shown_as or name,
            "custom": True,
            "orderable": True,
            "navigable": True,
            "searchable": searchable,
            "clauseNames": [f"cf[{number}]", f"{name}[Shown type]", name] if searchable else [],
            "schema": schema,
        }
        if self.deployment == "cloud":
            field |= {"key": field_id, "untranslatedName": name}
            if project:
                field["scope"] = {"type": "PROJECT", "project": {"id": self.id_of_project(project)}}
        self.fields.append(field)
        return field_id

    @staticmethod
    def id_of_project(key: str) -> str:
        return str(int.from_bytes(key.encode()))

    def fail_next(
        self,
        status: int,
        body: dict[str, Any] | bytes | None = None,
        times: int = 1,
        headers: dict[str, str] | None = None,
    ) -> None:
        """``bytes`` are sent as they are, e.g. HTML from a sign-in page; ``headers`` override the JSON content type."""
        self.queued.extend([(status, {} if body is None else body, headers or {})] * times)

    def raise_next(self, failure: type[httpx.TransportError], times: int = 1) -> None:
        self.queued.extend([failure] * times)

    def sent_jql(self) -> list[str]:
        """The searches made for issues, without the zero-result query Data Center validates a query with."""
        searches = [dict(request.url.params) for request in self.requests if "/api/2/search" in request.url.path]
        return [params.get("jql", "") for params in searches if params.get("maxResults") != "0"]

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queued:
            queued = self.queued.pop(0)
            if isinstance(queued, type):
                raise queued("simulated transport failure", request=request)
            return self._response(*queued)
        path = request.url.path
        params = dict(request.url.params)
        if path.endswith("/rest/api/2/myself"):
            return self._response(200, self._person(self.account))
        if versions := _VERSIONS_PATH.search(path):
            return self._versions(versions.group(1))
        if project := _PROJECT_PATH.search(path):
            return self._project(project.group(1))
        if comments := _COMMENTS_PATH.search(path):
            return self._response(200, self._comments_page(comments.group(1), params))
        if issue := _ISSUE_PATH.search(path):
            return self._issue(issue.group(1), params)
        if path.endswith("/rest/api/3/user/search") and self.deployment == "cloud":
            return self._response(200, self._people_like(params["query"], params))
        if path.endswith("/rest/api/2/user/search") and self.deployment == "data_center":
            return self._response(200, self._people_like(params["username"], params))
        if path.endswith("/rest/api/2/status"):
            return self._response(200, self.statuses)
        if path.endswith("/rest/api/2/field"):
            return self._response(200, self.fields)
        if path.endswith("/rest/api/3/changelog/bulkfetch") and self.deployment == "cloud":
            return self._bulk_histories(json.loads(request.content))
        if attachment := self._content_path.search(path):
            return self._file(attachment.group(1), params)
        if path.endswith("/rest/api/3/jql/parse") and self.deployment == "cloud":
            return self._response(200, self._parsed(json.loads(request.content)))
        if path.endswith("/rest/api/2/search") and params.get("maxResults") == "0":
            return self._validated(params["jql"])
        if path.endswith("/rest/api/2/search/jql") and self.deployment == "cloud":
            return self._response(200, self._cloud_search(params))
        if path.endswith("/rest/api/2/search") and self.deployment == "data_center":
            return self._response(200, self._data_center_search(params))
        return self._response(404, {"errorMessages": [f"No such endpoint {path} on {self.deployment}"]})

    def _project(self, key: str) -> httpx.Response:
        """Jira answers the same 404 for a missing project and for one the account may not browse. Issue types set to
        None leave the list out of the answer, as an older Data Center may."""
        if key in self.projects:
            answer: dict[str, Any] = {
                "id": self.id_of_project(key),
                "self": f"{self.site}/rest/api/2/project/{self.id_of_project(key)}",
                "key": self.renamed_projects.get(key, key),
                "name": self.project_names.get(key, f"Project {key}"),
            }
            issue_types = self.issue_types.get(key, ["Bug", "Story", "Task"])
            if issue_types is not None:
                answer["issueTypes"] = [
                    {"id": str(10000 + index), "name": name} for index, name in enumerate(issue_types)
                ]
            return self._response(200, answer)
        return self._response(404, {"errorMessages": [f"No project could be found with key '{key}'."], "errors": {}})

    def _issue(self, key: str, params: dict[str, str]) -> httpx.Response:
        """Jira answers the same 404 for a missing issue and for one the account may not browse, and takes an id in
        place of a key."""
        for hit in self.issues:
            if key in (hit["key"], hit["id"]):
                answer = {"id": hit["id"], "key": hit["key"], "self": hit["self"], "fields": {}}
                if params.get("expand") == "changelog":
                    answer["changelog"] = self._changelog(hit["key"], self.history_entries_of_an_issue)
                return self._response(200, answer)
        message = "Issue does not exist or you do not have permission to see it."
        return self._response(404, {"errorMessages": [message], "errors": {}})

    @property
    def _content_path(self) -> re.Pattern[str]:
        return _CLOUD_CONTENT_PATH if self.deployment == "cloud" else _DATA_CENTER_CONTENT_PATH

    def _file(self, attachment_id: str, params: dict[str, str]) -> httpx.Response:
        """Cloud redirects to its storage host unless told not to."""
        if self.deployment == "cloud" and params.get("redirect") != "false":
            return self._response(303, {}, {"Location": "https://media.atlassian.test/signed"})
        content, content_type = self.files[attachment_id]
        return self._response(200, content, {"Content-Type": f"{content_type};charset=UTF-8"})

    def _comments_page(self, key: str, params: dict[str, str]) -> dict[str, Any]:
        found, start = self.comments.get(key, []), int(params["startAt"])
        return {"startAt": start, "total": len(found), "comments": found[start : start + self.page_size]}

    def _changelog(self, key: str, most: int) -> dict[str, Any]:
        """The newest entries first, and the total even when some are left out."""
        entries = list(reversed(self.histories.get(key, [])))
        return {"startAt": 0, "maxResults": most, "total": len(entries), "histories": entries[:most]}

    def _bulk_histories(self, body: dict[str, Any]) -> httpx.Response:
        """Pages count items, so an entry can be split over two pages, and issues without a change are left out. The
        time is in milliseconds here, and the entries are ordered by id."""
        if len(body["issueIdsOrKeys"]) > 1_000 or len(body.get("fieldIds", [])) > 10:
            return self._response(400, {"errorMessages": ["Too many issues or fields."]})
        items = [
            (hit["id"], entry, item)
            for hit in self.issues
            if hit["id"] in body["issueIdsOrKeys"]
            for entry in reversed(self.histories.get(hit["key"], []))
            for item in entry["items"]
            if not body.get("fieldIds") or item["fieldId"] in body["fieldIds"]
        ]
        start = int(body.get("nextPageToken", "0"))
        logs: dict[str, dict[str, dict[str, Any]]] = {}
        for issue_id, entry, item in items[start : start + self.history_items_per_page]:
            created = int(datetime.fromisoformat(entry["created"]).timestamp() * 1000)
            whole = logs.setdefault(issue_id, {}).setdefault(entry["id"], {**entry, "created": created, "items": []})
            whole["items"].append(item)
        answer: dict[str, Any] = {
            "issueChangeLogs": [
                {"issueId": issue_id, "changeHistories": list(entries.values())} for issue_id, entries in logs.items()
            ]
        }
        if start + self.history_items_per_page < len(items):
            answer["nextPageToken"] = str(start + self.history_items_per_page)
        return self._response(200, answer)

    def _versions(self, key: str) -> httpx.Response:
        if key in self.projects:
            return self._response(200, self.versions.get(key, []))
        return self._response(404, {"errorMessages": [f"No project could be found with key '{key}'."], "errors": {}})

    def _problems(self, jql: str) -> list[str]:
        syntax = self._syntax_problems(jql)
        if syntax:
            return syntax
        unknown_fields = [
            f"Field '{field}' does not exist or you do not have permission to view it."
            for field in sorted(self.unknown_jql_fields)
            if field in jql
        ]
        known_versions = {version["name"] for hit in self.issues for version in hit["fields"]["fixVersions"]}
        unknown_versions = [
            f"The value '{version}' does not exist for the field 'fixVersion'."
            for version in (self._unescaped(raw) for raw in _FIX_VERSION.findall(jql))
            if version not in known_versions
        ]
        no_order = ["Field 'Rank' does not exist or this field cannot be sorted by."]
        unsortable = no_order if "ORDER BY Rank" in jql and not self.has_backlog_order else []
        return unknown_fields + unknown_versions + self._unknown_values(jql) + unsortable

    def _unknown_values(self, jql: str) -> list[str]:
        """Ticket keys and sprints that do not exist."""
        known = {hit["key"] for hit in self.issues}
        missing = [key for listed in _KEYS.findall(jql) for key in self._strings(listed) if key not in known]
        return [
            *(f"An issue with key '{key}' does not exist for field 'key'." for key in missing),
            *(
                f"Sprint with name '{name}' does not exist or you do not have permission to view it."
                for _, values in self._sprint_clauses(jql)
                for name in values
                if isinstance(name, str) and not self._sprints_meant([name])
            ),
        ]

    @property
    def _sprint_field(self) -> str | None:
        made_by = (
            (field["id"], (field.get("schema") or {}).get("custom", "")) for field in self.fields if "id" in field
        )
        return next((field_id for field_id, custom in made_by if custom.endswith(":gh-sprint")), None)

    def _sprint_clauses(self, jql: str) -> list[tuple[bool, list[str | int]]]:
        """Each condition on sprints by name or id: whether it asks for them, not against them, and the names as text
        and the ids as numbers. Conditions with a function such as ``openSprints()`` are not read."""
        if self._sprint_field is None:
            return []
        number = self._sprint_field.removeprefix("customfield_")
        pattern = _SPRINTS.replace("{field}", rf"cf\[{number}\]")
        return [
            (
                (operator or listing).lower() in ("=", "in"),
                [self._sprint_value(raw) for raw in re.findall(_VALUE, value or values)],
            )
            for operator, value, listing, values in re.findall(pattern, jql, re.IGNORECASE)
        ]

    @classmethod
    def _sprint_value(cls, raw: str) -> str | int:
        return int(raw) if raw.isdigit() else cls._unescaped(raw[1:-1] if raw[0] in "\"'" else raw)

    def _sprints_of(self, hit: dict[str, Any]) -> dict[int, str]:
        return self._names_by_id(hit["fields"].get(self._sprint_field) or [])

    @staticmethod
    def _names_by_id(sprints: list[dict[str, Any] | str]) -> dict[int, str]:
        """An object may lack anything but its id, for tests of a sprint that cannot be read."""
        read = [JiraSprint.from_answer(sprint, ZoneInfo("UTC")) for sprint in sprints if isinstance(sprint, str)]
        objects = {sprint["id"]: sprint.get("name") or "" for sprint in sprints if isinstance(sprint, dict)}
        return {sprint.id: sprint.name for sprint in read} | objects

    def _sprints_meant(self, values: list[str | int]) -> set[int]:
        """The ids of the sprints a condition finds. As measured on Cloud, a name finds every sprint whose name
        contains it, whatever the capitals, also one without a ticket in the project. Several spaces count as one
        here, which was not measured."""
        known = self._names_by_id(self.sprints_without_tickets)
        for hit in self.issues:
            known |= self._sprints_of(hit)
        texts = [" ".join(value.split()).casefold() for value in values if isinstance(value, str)]
        return {value for value in values if isinstance(value, int)} | {
            sprint_id for sprint_id, name in known.items() if any(t in " ".join(name.split()).casefold() for t in texts)
        }

    def _is_in_sprints(self, hit: dict[str, Any], clauses: list[tuple[bool, list[str | int]]]) -> bool:
        """Like Jira, ``!=`` and ``not in`` leave out the issues that were never in a sprint. One whose sprint cannot
        be read here is found, since Jira itself knows which one it is."""
        own = set(self._sprints_of(hit)) if clauses else set()
        if any(not isinstance(sprint_id, int) for sprint_id in own):
            return True
        return all(own and bool(own & self._sprints_meant(values)) == asked for asked, values in clauses)

    @staticmethod
    def _syntax_problems(jql: str) -> list[str]:
        """Parentheses read outside quoted strings, with ``\\`` escaping the next character, as Jira's parser does."""
        depth, quote, escaped = 0, None, False
        for position, character in enumerate(jql):
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif quote:
                quote = None if character == quote else quote
            elif character in "\"'":
                quote = character
            elif character in "()":
                depth += 1 if character == "(" else -1
                if depth < 0:
                    return [
                        "Error in the JQL Query: Expecting either 'OR' or 'AND' but got ')'. "
                        f"(line 1, character {position + 1})"
                    ]
        if quote or depth:
            return ["Error in the JQL Query: The query is not complete."]
        return []

    def _parsed(self, body: dict[str, Any]) -> Any:
        """Jira leaves ``errors`` out of a valid query's result; only ``query`` is always there."""
        self.validated.extend(body["queries"])
        if self.parse_answer_override is not None:
            return self.parse_answer_override(body["queries"])
        parsed = []
        for query in body["queries"]:
            problems = self._problems(query)
            parsed.append({"query": query, "errors": problems} if problems else {"query": query})
        return {"queries": parsed}

    def _validated(self, jql: str) -> httpx.Response:
        self.validated.append(jql)
        problems = self._problems(jql)
        if problems:
            return self._response(400, {"errorMessages": problems, "errors": {}})
        if self.dc_validation_body is not None:
            return self._response(200, self.dc_validation_body)
        return self._response(200, {"startAt": 0, "maxResults": 0, "total": 0, "issues": []})

    def _cloud_search(self, params: dict[str, str]) -> dict[str, Any]:
        if self.empty_first_page and "nextPageToken" not in params:
            return {"issues": [], "isLast": False, "nextPageToken": "0"}
        matching = self._matching(params["jql"])
        offset = 0 if self.stuck_page_tokens else int(params.get("nextPageToken", "0"))
        page = matching[offset : offset + self.page_size]
        is_last = offset + self.page_size >= len(matching)
        answer: dict[str, Any] = {"issues": [self._shaped(hit, params) for hit in page], "isLast": is_last}
        if not is_last and not self.withheld_page_token:
            answer["nextPageToken"] = str(offset + self.page_size)
        return answer

    def _data_center_search(self, params: dict[str, str]) -> dict[str, Any]:
        """Sorted by key whatever ``ORDER BY id`` says, as Data Center 11 does: ENG-50 (id 10134) before SD-1 (id
        10015)."""
        matching = self._matching(params["jql"])
        if "ORDER BY Rank" not in params["jql"]:
            matching = sorted(matching, key=self._key_order)
        start = int(params.get("startAt", "0"))
        return {
            "startAt": start,
            "maxResults": self.page_size,
            "total": len(matching) + self.overcount,
            "issues": [self._shaped(hit, params) for hit in matching[start : start + self.page_size]],
        }

    def _matching(self, jql: str) -> list[dict[str, Any]]:
        """Projects, fix versions, label equality and sprints, as far as these tests query them, in id order or in that
        of the backlog; labels are matched for test data only, never as evidence of how Jira combines clauses. A sprint
        narrows nothing in a query with OR or NOT, which are not read here."""
        assert jql.startswith("("), "the client parenthesises the query before appending to it"
        match = _PROJECTS.search(jql)
        listed = match.group(1) or f'"{match.group(2)}"'
        projects = {key.strip().strip('"') for key in listed.split(",")}
        labels = set(_LABEL.findall(jql))
        versions = {self._unescaped(raw) for raw in _FIX_VERSION.findall(jql)}
        version_ids = {part.strip() for found in _FIX_VERSION_IDS.findall(jql) for part in found.split(",")}
        combined = any(word for word in _CHOICE.findall(jql))
        sprints = [] if combined else self._sprint_clauses(jql)
        hits = [
            hit
            for hit in self.issues
            if hit["key"].rsplit("-", 1)[0] in projects
            and (not versions or versions & {version["name"] for version in hit["fields"]["fixVersions"]})
            and (not version_ids or version_ids & {version.get("id") for version in hit["fields"]["fixVersions"]})
            and (not labels or labels <= set(hit["fields"]["labels"]))
            and self._matches_keys_people_and_comments(hit, jql)
            and self._is_in_sprints(hit, sprints)
        ]
        if self.leaked_issue:
            hits.append(self.leaked_issue)
        if "ORDER BY Rank" in jql:
            return sorted(hits, key=lambda hit: (self._rank(hit["key"]), hit["key"]))
        return sorted(hits, key=lambda hit: int(hit["id"]))

    def _rank(self, key: str) -> int:
        """The place in ``backlog``; issues not named there share the last one."""
        return self.backlog.index(key) if key in self.backlog else len(self.backlog)

    def _matches_keys_people_and_comments(self, hit: dict[str, Any], jql: str) -> bool:
        """Conditions on a list of values, and words in comments. Like Jira, ``not in`` leaves out the issues that
        have nobody."""
        fields = hit["fields"]
        parent = (fields.get("parent") or {}).get("key")
        texts = " ".join(comment["body"] for comment in self.comments.get(hit["key"], [])).casefold()
        words = [self._strings(literal)[0].strip('"*').casefold() for literal in _COMMENT_TEXT.findall(jql)]
        return (
            all(hit["key"] in self._strings(listed) for listed in _KEYS.findall(jql))
            and all(parent in self._strings(listed) for listed in _PARENTS.findall(jql))
            and all(
                (person := self._person_id(fields.get(field))) is not None
                and (person in self._strings(listed)) == (operator == "in")
                for field, operator, listed in _PEOPLE.findall(jql)
            )
            and (not words or any(word in texts for word in words))
        )

    def _people_like(self, name: str, params: dict[str, str]) -> list[dict[str, Any]]:
        """Jira Cloud finds everyone who has ANY of the words, or a word that begins with one, and nobody whose account
        is deactivated."""
        on_tickets = [hit["fields"].get(field) for hit in self.issues for field in ("assignee", "reporter")]
        everyone = {self._person_id(one): one for one in map(self._person, [*on_tickets, *self.people]) if one}
        found = [
            one
            for one in everyone.values()
            if one.get("active", True)
            and any(there.startswith(word) for word in name.casefold().split() for there in self._words_of(one))
        ]
        return found[: int(params["maxResults"])]

    @staticmethod
    def _words_of(person: dict[str, Any]) -> list[str]:
        return person.get("displayName", "").casefold().split()

    def _person_id(self, person: dict[str, Any] | None) -> str | None:
        return (person or {}).get("accountId" if self.deployment == "cloud" else "name")

    @classmethod
    def _strings(cls, listed: str) -> list[str]:
        return [cls._unescaped(literal[1:-1]) for literal in re.findall(_STRING, listed)]

    @staticmethod
    def _key_order(hit: dict[str, Any]) -> tuple[str, int]:
        project, number = hit["key"].rsplit("-", 1)
        return project, int(number)

    def _shaped(self, hit: dict[str, Any], params: dict[str, str]) -> dict[str, Any]:
        """Only the requested fields, none at all on Cloud when no field is requested, and the rendered HTML and the
        history only when asked for."""
        wanted, expanded = params.get("fields", "").split(","), params.get("expand", "").split(",")
        shaped = {key: value for key, value in hit.items() if key not in ("fields", "renderedFields")}
        comments = self.comments.get(hit["key"], [])
        shown = comments[-_EMBEDDED_COMMENTS:]
        fields = {**hit["fields"], "comment": {"comments": [self._bare(c) for c in shown], "total": len(comments)}}
        selected = {name: value for name, value in fields.items() if name in wanted}
        if selected or self.deployment == "data_center":
            shaped["fields"] = selected
        if "renderedFields" in expanded:
            rendered = {**hit["renderedFields"], "comment": {"comments": [self._rendered(c) for c in shown]}}
            shaped["renderedFields"] = {name: value for name, value in rendered.items() if name in wanted}
        if "changelog" in expanded:
            shaped["changelog"] = self._changelog(hit["key"], self.history_entries_in_a_search)
        return shaped

    @staticmethod
    def _bare(comment: dict[str, Any]) -> dict[str, Any]:
        return {name: value for name, value in comment.items() if name != "renderedBody"}

    @staticmethod
    def _rendered(comment: dict[str, Any]) -> dict[str, Any]:
        return {"id": comment["id"], "body": comment["renderedBody"]}

    @staticmethod
    def _unescaped(literal: str) -> str:
        return re.sub(r"\\(.)", r"\1", literal)

    @staticmethod
    def _response(
        status: int, body: dict[str, Any] | list[Any] | bytes, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        content = body if isinstance(body, bytes) else json.dumps(body).encode()
        return httpx.Response(status, content=content, headers={"Content-Type": "application/json", **(headers or {})})
