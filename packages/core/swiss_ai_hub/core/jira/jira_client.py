import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Annotated, Any, ClassVar, Self
from urllib.parse import quote

import httpx

from swiss_ai_hub.core.jira.jira_attachment import JiraAttachment
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig, JiraDeployment
from swiss_ai_hub.core.jira.jira_error import JiraError
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_picture_error import JiraPictureError
from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
from swiss_ai_hub.core.jira.jira_ticket_comment import JiraTicketComment
from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError

_SEARCH_PATHS: dict[str, str] = {"cloud": "rest/api/2/search/jql", "data_center": "rest/api/2/search"}
_PEOPLE_SEARCHES: dict[str, tuple[str, str]] = {
    "cloud": ("rest/api/3/user/search", "query"),
    "data_center": ("rest/api/2/user/search", "username"),
}
_BULK_HISTORY_PATH = "rest/api/3/changelog/bulkfetch"
_NOT_VISIBLE = (403, 404)
_BACKLOG_CHANGED = "The order of the Jira backlog changed while it was being read; please ask again."
_URL_HINT = "check the URL (a sign-in page or a proxy may be in front of it)."

logger = logging.getLogger(__name__)


class JiraClient:
    """Reads Jira Cloud or Data Center over REST v2, which both still serve; v3 would return rich text as JSON.

    Opened per read from a connection config and closed after it. The token reaches Jira only through the client's
    auth, never a URL, a log line or an error. Nothing here writes to Jira: the two POSTs ask Cloud to parse a query and
    to return change histories.
    Throttling (429) and gateway errors are waited out a few times, never for longer than a chat can wait.
    """

    MAX_ATTEMPTS: ClassVar[int] = 4
    MAX_RETRY_WAIT_SECONDS: ClassVar[float] = 30.0
    FIRST_RETRY_WAIT_SECONDS: ClassVar[float] = 1.0
    RETRIED_STATUSES: ClassVar[frozenset[int]] = frozenset({429, 502, 503, 504})
    HISTORIES_ASKED_AT_ONCE: ClassVar[int] = 1_000
    CHANGES_PER_PAGE: ClassVar[int] = 10_000
    COMMENTS_PER_PAGE: ClassVar[int] = 100
    MOST_PEOPLE: ClassVar[dict[JiraDeployment, int]] = {"cloud": 1_000, "data_center": 100}

    def __init__(
        self,
        http: Annotated[httpx.AsyncClient, "Signed-in client whose base URL is Jira's, ending in a slash"],
        deployment: Annotated[JiraDeployment, "Which Jira answers; decides the search endpoint and its paging"],
        page_size: Annotated[int, "Issues asked for per search page"],
    ):
        self._http = http
        self.deployment = deployment
        self._page_size = page_size

    @classmethod
    @asynccontextmanager
    async def connect(
        cls, connection: Annotated[JiraConnectionConfig, "Where Jira is and how to sign in"]
    ) -> AsyncIterator[Self]:
        """Cloud signs in with the account e-mail and an API token, Data Center with a personal access token."""
        cloud = connection.deployment == "cloud"
        async with httpx.AsyncClient(
            base_url=f"{connection.base_url.rstrip('/')}/",
            auth=httpx.BasicAuth(connection.email, connection.api_token) if cloud else None,
            headers={"Accept": "application/json"}
            | ({} if cloud else {"Authorization": f"Bearer {connection.api_token}"}),
            timeout=connection.request_timeout_seconds,
            follow_redirects=False,
        ) as http:
            yield cls(http, connection.deployment, connection.page_size)

    async def search(
        self,
        jql: Annotated[str, "A JQL query without ORDER BY"],
        fields: Annotated[list[str], "Issue fields to return"],
        rendered: Annotated[bool, "Also return the HTML Jira renders for rich-text fields"] = False,
        limit: Annotated[int | None, "Fail rather than return more issues than this"] = None,
        for_histories: Annotated[bool, "The issues are passed on to `histories`"] = False,
        ranked: Annotated[bool, "Highest in the backlog first, instead of by id"] = False,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Every issue the JQL matches, a page at a time.

        Paging ends only when Jira says the result is exhausted, never on a page shorter than asked for: Cloud returns
        fewer issues per page when the fields are large. The query is parenthesised before the order is appended, so
        an ``OR`` in it stays one condition. ``for_histories`` changes nothing on Cloud, whose search would cut a
        history short; on Data Center only a search or the issue itself carries one.
        """
        params: dict[str, Any] = {"fields": ",".join(fields), "maxResults": self._page_size}
        expanded = ["renderedFields"] if rendered else []
        if for_histories and self.deployment == "data_center":
            expanded.append("changelog")
        if expanded:
            params["expand"] = ",".join(expanded)
        pages = (
            self._search_cloud(self.in_order(jql, ranked), params, limit, ranked)
            if self.deployment == "cloud"
            else self._search_data_center(self.in_order(jql, ranked), params, limit, ranked)
        )
        async for page in pages:
            yield page

    @staticmethod
    def in_order(
        jql: Annotated[str, "A JQL query without ORDER BY"],
        ranked: Annotated[bool, "Highest in the backlog first, instead of by id"],
    ) -> str:
        """The query as `search` sends it. The key decides between equal ranks, so that pages neither repeat nor lose
        an issue."""
        return f"({jql}) ORDER BY {'Rank ASC, key ASC' if ranked else 'id ASC'}"

    async def comments(self, issue_key: Annotated[str, "Issue key"]) -> list[dict[str, Any]]:
        """Every comment the account may see, each with its ``renderedBody``. A search embeds only the newest 20.

        Fewer than Jira's total is no error, because the total might count comments the account cannot see; a caller
        compares the two and says so.
        """
        found: list[dict[str, Any]] = []
        while True:
            page = await self._get(
                f"rest/api/2/issue/{quote(issue_key, safe='')}/comment",
                {"startAt": len(found), "maxResults": self.COMMENTS_PER_PAGE, "expand": "renderedBody"},
            )
            comments = page.get("comments") or []
            found += comments
            if len(found) >= JiraTicketComment.total_of(page, issue_key) or not comments:
                return found

    async def histories(
        self,
        issues: Annotated[Sequence[dict[str, Any]], "Issues of a `search` with ``for_histories``"],
        field: Annotated[str | None, "Only changes of this field, which spares Cloud the rest"] = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """The history entries of every issue by its id, in no order; an issue never changed has none.

        Either every history is whole or this fails: a count of changes must never miss one unnoticed. Data Center
        always returns every field's changes.
        """
        if self.deployment == "cloud":
            return await self._cloud_histories([issue["id"] for issue in issues], field)
        return {issue["id"]: await self._data_center_history(issue) for issue in issues}

    async def statuses(self) -> list[dict[str, Any]]:
        """Every status the account can see, of whatever project; several can share one name."""
        return await self._get_list("rest/api/2/status")

    async def people(self, name: Annotated[str, "A name or a part of it"]) -> list[dict[str, Any]]:
        """The first ``MOST_PEOPLE`` active accounts Jira finds for the name, those too that share only one word of it.
        Without the permission "Browse users and groups" Jira answers with nobody, not with an error."""
        path, parameter = _PEOPLE_SEARCHES[self.deployment]
        return await self._get_list(path, {parameter: name, "maxResults": self.MOST_PEOPLE[self.deployment]})

    async def fields(self) -> list[dict[str, Any]]:
        """Every field the account can see, those of Jira itself and custom ones, of whatever project."""
        return await self._get_list("rest/api/2/field")

    async def attachment_bytes(self, attachment: Annotated[JiraAttachment, "A picture attached to a ticket"]) -> bytes:
        """The picture itself, from Jira's own host only. Type and size are checked again while reading, because what
        the ticket says of a file may be wrong. Not retried: an answer can do without a picture."""
        if not attachment.is_readable_picture:
            raise JiraPictureError(f"{attachment.filename} is not a picture this read supports, or it is too large.")
        path, params = self._attachment_address(attachment)
        try:
            async with self._http.stream("GET", path, params=params, headers={"Accept": "*/*"}) as response:
                if not response.is_success:
                    await response.aread()
                    raise JiraRequestError.from_response(response)
                return await self._picture(response, attachment)
        except httpx.TransportError as failed:
            raise self._unreachable(failed) from failed

    async def myself(self) -> dict[str, Any]:
        """The account the credentials sign in as; the cheapest call that fails on wrong credentials."""
        return await self._get("rest/api/2/myself", {})

    async def project(self, key: Annotated[str, "Project key"]) -> dict[str, Any]:
        """Answers 404 for a project that does not exist and for one the account cannot browse alike."""
        return await self._get(f"rest/api/2/project/{quote(key, safe='')}", {})

    async def issue_exists(self, key: Annotated[str, "Issue key"]) -> bool:
        """False for an issue that does not exist and for one the account cannot browse alike, told by the status
        alone: Jira words the problem in the account's language. A moved issue is still found under its old key."""
        try:
            await self._get(f"rest/api/2/issue/{quote(key, safe='')}", {"fields": "none"})
        except JiraRequestError as refused:
            if refused.status_code not in _NOT_VISIBLE:
                raise
            return False
        return True

    async def project_versions(self, key: Annotated[str, "Project key"]) -> list[dict[str, Any]]:
        """Every version of a project, archived ones included, as Cloud and Data Center both list them."""
        return await self._get_list(f"rest/api/2/project/{quote(key, safe='')}/versions")

    async def jql_problems(
        self, queries: Annotated[Sequence[str], "JQL queries without ORDER BY, none of them blank"]
    ) -> list[list[str]]:
        """What is wrong with each query, checked before it is used: one list per query, in the order given.

        Cloud search answers an invalid clause with no issues instead of an error, which would look like an empty
        result; its parse endpoint still names the problem, asked one query per request, since Jira promises neither
        the order of its results nor that they repeat the query unchanged. Data Center search validates a query and
        answers 400. An answer in another shape raises `JiraMalformedAnswerError`, since read leniently it would pass
        for a valid query.
        """
        if any(not query.strip() for query in queries):
            raise ValueError("A blank query cannot be validated; Jira's parse endpoint refuses it.")
        if self.deployment == "cloud":
            return [await self._cloud_jql_problems(query) for query in queries]
        return [await self._data_center_jql_problems(query) for query in queries]

    async def _cloud_jql_problems(self, query: str) -> list[str]:
        """Only ``query`` is required in the parsed entry; ``errors`` is left out for a valid one."""
        path = "rest/api/3/jql/parse"
        answer = await self._send("POST", path, params={"validation": "strict"}, json={"queries": [query]})
        parsed = answer.get("queries") if isinstance(answer, dict) else None
        if not isinstance(parsed, list) or len(parsed) != 1:
            raise JiraMalformedAnswerError(
                f"Jira answered POST /{path} for one query without exactly one parse result; {_URL_HINT}"
            )
        return self._parse_result(parsed[0], query, path)

    @staticmethod
    def _parse_result(entry: Any, query: str, path: str) -> list[str]:
        """A result repeating another text only warns: Jira may normalise the query it repeats, and raising would
        refuse every valid query of that form."""
        if not isinstance(entry, dict):
            raise JiraMalformedAnswerError(f"Jira answered POST /{path} with a parse result that is not an object.")
        errors = entry.get("errors", [])
        if not isinstance(errors, list) or not all(isinstance(error, str) for error in errors):
            raise JiraMalformedAnswerError(f"Jira answered POST /{path} with errors that are not a list of texts.")
        if " ".join(str(entry.get("query", "")).split()) != " ".join(query.split()):
            logger.warning("Jira's parse result does not repeat the query it was asked about.")
        return errors

    async def _data_center_jql_problems(self, query: str) -> list[str]:
        try:
            answer = await self._get(_SEARCH_PATHS["data_center"], {"jql": query, "maxResults": 0, "startAt": 0})
        except JiraRequestError as refused:
            if refused.status_code != 400:
                raise
            return [refused.jira_messages or str(refused)]
        total = answer.get("total")
        if not isinstance(total, int) or isinstance(total, bool):
            raise JiraMalformedAnswerError(
                f"Jira answered GET /{_SEARCH_PATHS['data_center']} without a count of the matches; {_URL_HINT}"
            )
        return []

    async def _search_cloud(
        self, jql: str, params: dict[str, Any], limit: int | None, ranked: bool
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Cloud's search pages by token and gives no count, so the limit is checked as issues arrive.

        Only its end marker or a missing token ends the search. An empty page with a token is followed by the next
        one, and an answer that says there is more without a token fails: ending there would look like a complete
        result with too few tickets.
        """
        token: str | None = None
        tokens: set[str] = set()
        seen: set[str] = set()
        while True:
            page_params = {**params, "jql": jql}
            if token:
                page_params["nextPageToken"] = token
            page = await self._get(_SEARCH_PATHS["cloud"], page_params)
            issues = page.get("issues") or []
            self._require_progress(issues, seen, ranked)
            if limit is not None and len(seen) > limit:
                raise JiraTooManyTicketsError(limit, None)
            if issues:
                yield issues
            if page.get("isLast"):
                return
            token = self._next_token(page, tokens)
            if token is None:
                self._require_no_more(page)
                return

    @staticmethod
    def _require_no_more(page: dict[str, Any]) -> None:
        if page.get("isLast") is False:
            raise JiraError(
                "Jira says there are more tickets but not how to read them; the search stops so that no ticket "
                "is silently missing."
            )

    @staticmethod
    def _next_token(page: dict[str, Any], tokens: set[str]) -> str | None:
        """Remembered in ``tokens``, since a token returned twice would page in a circle, even over empty pages."""
        token = page.get("nextPageToken")
        if not token:
            return None
        if token in tokens:
            raise JiraError("Jira returned the same page token twice; the paging is stuck.")
        tokens.add(token)
        return token

    async def _search_data_center(
        self, jql: str, params: dict[str, Any], limit: int | None, ranked: bool
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Data Center pages by offset, which takes any stable order: its ``ORDER BY id`` sorts by key, so the
        keyset ``id > N`` the pipeline syncs one project with skips issues as soon as a query spans projects.

        Offsets past 10,000 fail on Data Center 11 with OpenSearch, and the limit keeps a read below that. The first
        page counts every match: a search over the limit fails before a second page is fetched, and paging that lost
        issues (one deleted mid-search) fails instead of returning a partial list.
        """
        start = 0
        seen: set[str] = set()
        counted: int | None = None
        while True:
            page = await self._get(_SEARCH_PATHS["data_center"], {**params, "jql": jql, "startAt": start})
            if counted is None:
                counted = page.get("total", 0)
                if limit is not None and counted > limit:
                    raise JiraTooManyTicketsError(limit, counted)
            issues = page.get("issues") or []
            self._require_progress(issues, seen, ranked)
            if issues:
                yield issues
            start += len(issues)
            if not issues or start >= page.get("total", 0):
                break
        if len(seen) < counted:
            raise JiraError(
                f"Jira counted {counted} issues for the query but paging returned {len(seen)}; the search stops so "
                "that no issue is silently missing."
            )

    @staticmethod
    def _require_progress(issues: list[dict[str, Any]], seen: set[str], ranked: bool) -> None:
        """An issue seen twice means the paging went in a circle, as Cloud's page tokens have been reported to do; it
        would never end. In backlog order it far more likely means that someone moved the issue between two pages."""
        for issue in issues:
            if issue["id"] in seen:
                if ranked:
                    raise JiraError(_BACKLOG_CHANGED)
                raise JiraError(f"Jira returned {issue['key']} twice while paging a search; the paging is stuck.")
            seen.add(issue["id"])

    async def _cloud_histories(self, issue_ids: list[str], field: str | None) -> dict[str, list[dict[str, Any]]]:
        """Jira can split one entry over two pages, so its items are put together by the entry's id: what one person
        changed at one moment has to stay one entry."""
        entries: dict[str, dict[str, dict[str, Any]]] = {issue_id: {} for issue_id in issue_ids}
        for start in range(0, len(issue_ids), self.HISTORIES_ASKED_AT_ONCE):
            asked = issue_ids[start : start + self.HISTORIES_ASKED_AT_ONCE]
            async for history in self._bulk_histories(asked, field):
                of_issue = entries[str(history["issueId"])]
                for entry in history["changeHistories"]:
                    of_issue.setdefault(entry["id"], {**entry, "items": []})["items"].extend(entry["items"])
        return {issue_id: list(of_issue.values()) for issue_id, of_issue in entries.items()}

    async def _bulk_histories(self, issue_ids: list[str], field: str | None) -> AsyncIterator[dict[str, Any]]:
        """Issues without a change are left out of the answer."""
        body: dict[str, Any] = {"issueIdsOrKeys": issue_ids, "maxResults": self.CHANGES_PER_PAGE}
        if field:
            body["fieldIds"] = [field]
        tokens: set[str] = set()
        while True:
            answer = await self._send("POST", _BULK_HISTORY_PATH, json=body)
            histories = answer.get("issueChangeLogs") if isinstance(answer, dict) else None
            if not isinstance(histories, list):
                raise JiraMalformedAnswerError(
                    f"Jira answered POST /{_BULK_HISTORY_PATH} without a list of histories; {_URL_HINT}"
                )
            for history in histories:
                yield history
            token = self._next_token(answer, tokens)
            if token is None:
                return
            body["nextPageToken"] = token

    async def _data_center_history(self, issue: dict[str, Any]) -> list[dict[str, Any]]:
        """The search should carry the whole history. Where it holds fewer entries than Jira counts, the issue is read
        on its own, and entries still missing fail the read."""
        history = issue.get("changelog")
        if not self._is_whole(history):
            path = f"rest/api/2/issue/{quote(issue['id'], safe='')}"
            history = (await self._get(path, {"fields": "none", "expand": "changelog"})).get("changelog")
        if not self._is_whole(history):
            raise JiraError(
                f"Jira returned only part of the change history of {issue['key']}; the read stops so that no change is "
                "silently missing."
            )
        return history["histories"]

    @staticmethod
    def _is_whole(history: Any) -> bool:
        """Without a total nothing says that the history is complete."""
        entries, total = (history.get("histories"), history.get("total")) if isinstance(history, dict) else (None, None)
        return isinstance(entries, list) and isinstance(total, int) and len(entries) >= total

    def _attachment_address(self, attachment: JiraAttachment) -> tuple[str, dict[str, str]]:
        """Cloud would redirect to a storage host, which ``redirect=false`` avoids. Data Center has no such endpoint,
        so its own address of the file is used, but only below the URL the token belongs to."""
        if self.deployment == "cloud":
            return f"rest/api/2/attachment/content/{quote(attachment.id, safe='')}", {"redirect": "false"}
        address, base = httpx.URL(attachment.content_url), self._http.base_url
        same_host = (address.scheme, address.host, address.port) == (base.scheme, base.host, base.port)
        if not same_host or not address.path.startswith(base.path) or ".." in address.path.split("/"):
            raise JiraPictureError(f"{attachment.filename} is not at the address of this Jira.")
        return attachment.content_url, {}

    @staticmethod
    async def _picture(response: httpx.Response, attachment: JiraAttachment) -> bytes:
        content_type = JiraAttachment.bare_type(response.headers.get("Content-Type", ""))
        if content_type not in JiraAttachment.PICTURE_TYPES:
            raise JiraPictureError(
                f"Jira answered {attachment.filename} with {content_type or 'no content type'}, which is no picture."
            )
        content = bytearray()
        async for part in response.aiter_bytes():
            content += part
            if len(content) > JiraAttachment.LARGEST_PICTURE_BYTES:
                raise JiraPictureError(f"{attachment.filename} is larger than Jira said, and too large to read.")
        return bytes(content)

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        answer = await self._send("GET", path, params=params)
        if not isinstance(answer, dict):
            raise JiraMalformedAnswerError(
                f"Jira answered GET /{path} with a {type(answer).__name__} instead of an object."
            )
        return answer

    async def _get_list(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Versions, statuses, fields and people are JSON arrays; every other answer read here is an object."""
        answer = await self._send("GET", path, params=params or {})
        if not isinstance(answer, list):
            raise JiraMalformedAnswerError(
                f"Jira answered GET /{path} with a {type(answer).__name__} instead of a list."
            )
        return answer

    async def _send(self, method: str, path: str, **request: Any) -> Any:
        """Only GETs and Cloud's two read-only POSTs pass through here, so a retried request changes nothing."""
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            response = await self._attempt(method, path, request, last=attempt == self.MAX_ATTEMPTS)
            if response is None:
                await asyncio.sleep(self._backoff(attempt))
                continue
            if response.status_code in self.RETRIED_STATUSES and attempt < self.MAX_ATTEMPTS:
                await asyncio.sleep(self._allowed_wait(response, attempt))
                continue
            if not response.is_success:
                raise JiraRequestError.from_response(response)
            return self._json(response)
        raise AssertionError("unreachable: the last attempt returns or raises")

    async def _attempt(self, method: str, path: str, request: dict[str, Any], last: bool) -> httpx.Response | None:
        """None when the connection was refused and another attempt may follow: the request never reached Jira."""
        try:
            return await self._http.request(method, path, **request)
        except (httpx.ConnectError, httpx.ConnectTimeout) as unreachable:
            if last:
                raise self._unreachable(unreachable) from unreachable
            return None
        except httpx.TransportError as failed:
            raise self._unreachable(failed) from failed

    @classmethod
    def _allowed_wait(cls, response: httpx.Response, attempt: int) -> float:
        """A wait longer than a chat can take fails at once instead of being slept."""
        wait = cls._retry_wait(response, attempt)
        if wait > cls.MAX_RETRY_WAIT_SECONDS:
            raise JiraRequestError.from_response(response, f"Jira asks to wait {wait:.0f} s, so try again later")
        return wait

    def _unreachable(self, failure: httpx.TransportError) -> JiraError:
        """Names the host, never the full URL, whose query string carries the JQL."""
        return JiraError(f"Jira at {self._http.base_url.host} did not respond ({type(failure).__name__}).")

    @classmethod
    def _backoff(cls, attempt: int) -> float:
        return cls.FIRST_RETRY_WAIT_SECONDS * 2 ** (attempt - 1)

    @classmethod
    def _retry_wait(cls, response: httpx.Response, attempt: int) -> float:
        """``Retry-After`` is either seconds or an HTTP date; without it the wait doubles with each attempt."""
        header = response.headers.get("Retry-After", "").strip()
        if not header:
            return cls._backoff(attempt)
        if header.isdigit():
            return float(header)
        try:
            when = parsedate_to_datetime(header)
        except (TypeError, ValueError):
            return cls._backoff(attempt)
        when = when if when.tzinfo else when.replace(tzinfo=UTC)
        return max(0.0, (when - datetime.now(UTC)).total_seconds())

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        """A single sign-on page or a proxy in front of Jira answers 200 with HTML, which is no answer at all."""
        content_type = response.headers.get("Content-Type", "")
        if "json" not in content_type:
            raise JiraMalformedAnswerError(
                f"The Jira URL answered {response.request.method} {response.request.url.path} with "
                f"{content_type.split(';')[0] or 'no content type'} instead of JSON, so it does not lead to Jira's "
                f"REST API; {_URL_HINT}"
            )
        return response.json()
