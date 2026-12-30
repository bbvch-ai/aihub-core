"""What `JiraClient` reads besides tickets: comments, change histories, the status list and pictures.

Data Center is simulated from its API description only; no server was available to check it against.
"""

import json
from typing import Any

import httpx
import pytest

from swiss_ai_hub.core.jira.jira_attachment import JiraAttachment
from swiss_ai_hub.core.jira.jira_client import JiraClient
from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_error import JiraError
from swiss_ai_hub.core.jira.jira_malformed_answer_error import JiraMalformedAnswerError
from swiss_ai_hub.core.jira.jira_picture_error import JiraPictureError
from swiss_ai_hub.core.jira.jira_request_error import JiraRequestError
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira

_EDITIONS = ["cloud", "data_center"]
_ANNA = {"accountId": "a-1", "name": "ameier", "displayName": "Anna Meier"}
_SCOPE = 'project in ("AAA")'
_DATA_CENTER_SITE = "https://jira.acme.ch/jira"


def _jira(monkeypatch: pytest.MonkeyPatch, deployment: str, issues: int = 3) -> FakeJira:
    site = "https://acme.atlassian.net" if deployment == "cloud" else _DATA_CENTER_SITE
    jira = FakeJira(deployment=deployment, site=site, page_size=2)
    for number in range(1, issues + 1):
        jira.add_issue(f"AAA-{number}")
    jira.install(monkeypatch)
    return jira


def _connect(jira: FakeJira) -> Any:
    return JiraClient.connect(
        JiraConnectionConfig(
            base_url=jira.site, deployment=jira.deployment, email="bot@acme.test", api_token="s3cret-token"
        )
    )


async def _histories(jira: FakeJira, field: str | None = None) -> dict[str, list[dict[str, Any]]]:
    async with _connect(jira) as client:
        issues = [hit async for page in client.search(_SCOPE, ["status"], for_histories=True) for hit in page]
        by_id = await client.histories(issues, field)
        return {issue["key"]: by_id[issue["id"]] for issue in issues}


def _bulk_requests(jira: FakeJira) -> list[dict[str, Any]]:
    return [json.loads(request.content) for request in jira.requests if "bulkfetch" in request.url.path]


class TestComments:
    @pytest.mark.asyncio
    async def test_every_comment_is_read_across_pages(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        for number in range(5):
            jira.add_comment("AAA-1", f"Comment {number}")

        async with _connect(jira) as client:
            comments = await client.comments("AAA-1")

        assert [comment["renderedBody"] for comment in comments] == [f"<p>Comment {n}</p>" for n in range(5)]
        assert [request.url.params["startAt"] for request in jira.requests] == ["0", "2", "4"]

    @pytest.mark.asyncio
    async def test_a_ticket_without_comments_has_none(self, monkeypatch: pytest.MonkeyPatch):
        async with _connect(_jira(monkeypatch, "cloud")) as client:
            assert await client.comments("AAA-1") == []

    @pytest.mark.asyncio
    async def test_fewer_comments_than_counted_are_returned(self, monkeypatch: pytest.MonkeyPatch):
        """The total might count comments the account cannot see."""
        jira = _jira(monkeypatch, "cloud")
        jira.fail_next(200, {"total": 3, "comments": [{"id": "1"}]})
        jira.fail_next(200, {"total": 3, "comments": []})

        async with _connect(jira) as client:
            assert await client.comments("AAA-1") == [{"id": "1"}]

    @pytest.mark.asyncio
    async def test_comments_without_a_total_are_malformed(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.fail_next(200, {"comments": [{"id": "1"}]})

        async with _connect(jira) as client:
            with pytest.raises(JiraMalformedAnswerError, match="comments of AAA-1 without their total"):
                await client.comments("AAA-1")


class TestHistories:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_every_issue_has_its_history_even_when_it_never_changed(
        self, monkeypatch: pytest.MonkeyPatch, deployment: str
    ):
        jira = _jira(monkeypatch, deployment)
        jira.add_change("AAA-1", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))
        jira.add_change("AAA-1", "2026-07-02T08:00:00.000+0000", _ANNA, ("assignee", "", "Anna Meier"))
        jira.add_change("AAA-3", "2026-07-03T08:00:00.000+0000", None, ("status", "To Do", "Closed"))

        histories = await _histories(jira)

        assert {key: len(entries) for key, entries in histories.items()} == {"AAA-1": 2, "AAA-2": 0, "AAA-3": 1}

    @pytest.mark.asyncio
    async def test_an_entry_split_over_two_pages_is_put_together(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.history_items_per_page = 1
        jira.add_change(
            "AAA-1", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"), ("resolution", "", "Fixed")
        )

        [entry] = (await _histories(jira))["AAA-1"]

        assert [item["field"] for item in entry["items"]] == ["status", "resolution"]
        assert len(_bulk_requests(jira)) == 2

    @pytest.mark.asyncio
    async def test_cloud_is_asked_for_one_field_only(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.add_change(
            "AAA-1", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"), ("labels", "", "x")
        )

        [entry] = (await _histories(jira, "status"))["AAA-1"]

        assert [item["field"] for item in entry["items"]] == ["status"]
        assert _bulk_requests(jira)[0]["fieldIds"] == ["status"]

    @pytest.mark.asyncio
    async def test_cloud_is_asked_for_a_thousand_issues_at_a_time(self, monkeypatch: pytest.MonkeyPatch):
        """Jira refuses more in one request."""
        jira = _jira(monkeypatch, "cloud", issues=1_001)
        jira.page_size = 100
        jira.add_change("AAA-1001", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))

        histories = await _histories(jira)

        assert [len(request["issueIdsOrKeys"]) for request in _bulk_requests(jira)] == [1_000, 1]
        assert len(histories["AAA-1001"]) == 1

    @pytest.mark.asyncio
    async def test_no_issue_asks_nothing(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        async with _connect(jira) as client:
            assert await client.histories([]) == {}

        assert jira.requests == []

    @pytest.mark.asyncio
    async def test_a_failing_history_request_fails_the_read(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud", issues=1)
        async with _connect(jira) as client:
            jira.fail_next(500)
            with pytest.raises(JiraRequestError):
                await client.histories([{"id": "10001", "key": "AAA-1"}])

    @pytest.mark.asyncio
    async def test_an_answer_without_histories_is_malformed(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud", issues=1)
        async with _connect(jira) as client:
            jira.fail_next(200, {})
            with pytest.raises(JiraMalformedAnswerError, match="without a list of histories"):
                await client.histories([{"id": "10001", "key": "AAA-1"}])

    @pytest.mark.asyncio
    async def test_a_page_token_that_loops_fails(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud", issues=1)
        async with _connect(jira) as client:
            jira.fail_next(200, {"issueChangeLogs": [], "nextPageToken": "same"}, times=2)
            with pytest.raises(JiraError, match="the paging is stuck"):
                await client.histories([{"id": "10001", "key": "AAA-1"}])


class TestDataCenterHistories:
    @pytest.mark.asyncio
    async def test_the_history_comes_with_the_search(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "data_center")
        jira.add_change("AAA-1", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))

        await _histories(jira)

        assert {request.url.path for request in jira.requests} == {"/jira/rest/api/2/search"}
        assert jira.requests[0].url.params["expand"] == "changelog"

    @pytest.mark.asyncio
    async def test_a_history_the_search_cut_short_is_read_on_its_own(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "data_center")
        jira.history_entries_in_a_search = 1
        for day in (1, 2, 3):
            jira.add_change("AAA-2", f"2026-07-0{day}T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))
        jira.add_change("AAA-1", "2026-07-01T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))

        histories = await _histories(jira)

        assert (len(histories["AAA-1"]), len(histories["AAA-2"])) == (1, 3)
        assert [r.url.path for r in jira.requests if "/issue/" in r.url.path] == ["/jira/rest/api/2/issue/10002"]

    @pytest.mark.asyncio
    async def test_entries_that_stay_missing_fail_the_read(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "data_center")
        jira.history_entries_in_a_search = jira.history_entries_of_an_issue = 1
        for day in (1, 2):
            jira.add_change("AAA-2", f"2026-07-0{day}T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))

        with pytest.raises(JiraError, match="only part of the change history of AAA-2"):
            await _histories(jira)


class TestStatuses:
    @pytest.mark.asyncio
    async def test_the_list_is_read(self, monkeypatch: pytest.MonkeyPatch):
        async with _connect(_jira(monkeypatch, "cloud")) as client:
            assert [status["name"] for status in await client.statuses()][:2] == ["To Do", "In Progress"]


class TestAttachmentBytes:
    @staticmethod
    async def _read(jira: FakeJira, **changed: Any) -> bytes:
        [answer] = jira.hit_of("AAA-1")["fields"]["attachment"]
        attachment = JiraAttachment.from_answer(answer).model_copy(update=changed)
        async with _connect(jira) as client:
            return await client.attachment_bytes(attachment)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("deployment", _EDITIONS)
    async def test_a_picture_comes_from_jiras_own_host(self, monkeypatch: pytest.MonkeyPatch, deployment: str):
        jira = _jira(monkeypatch, deployment)
        jira.add_attachment("AAA-1", "login.png", b"PNG bytes")

        assert await self._read(jira) == b"PNG bytes"
        assert [str(request.url).startswith(f"{jira.site}/") for request in jira.requests] == [True]

    @pytest.mark.asyncio
    async def test_a_redirect_is_not_followed(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.add_attachment("AAA-1", "login.png")
        jira.fail_next(303, headers={"Location": "https://media.atlassian.test/signed"})

        with pytest.raises(JiraRequestError, match="redirects are not followed"):
            await self._read(jira)
        assert len(jira.requests) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "address",
        [
            "https://example.com/jira/secure/attachment/1/a.png",
            "http://jira.acme.ch/jira/secure/attachment/1/a.png",
            "https://jira.acme.ch:8443/jira/secure/attachment/1/a.png",
            "https://jira.acme.ch/other/secure/attachment/1/a.png",
            "https://jira.acme.ch/jira/../admin/a.png",
            "https://jira.acme.ch/jira/%2e%2e/admin/a.png",
            "",
        ],
    )
    async def test_data_center_reads_no_other_address(self, monkeypatch: pytest.MonkeyPatch, address: str):
        jira = _jira(monkeypatch, "data_center")
        jira.add_attachment("AAA-1", "login.png")

        with pytest.raises(JiraPictureError, match="not at the address of this Jira"):
            await self._read(jira, content_url=address)
        assert jira.requests == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "changed", [{"mime_type": "application/pdf"}, {"mime_type": "image/svg+xml"}, {"size": 5_000_001}]
    )
    async def test_another_type_or_a_large_file_is_never_asked_for(
        self, monkeypatch: pytest.MonkeyPatch, changed: dict[str, Any]
    ):
        jira = _jira(monkeypatch, "cloud")
        jira.add_attachment("AAA-1", "login.png")

        with pytest.raises(JiraPictureError):
            await self._read(jira, **changed)
        assert jira.requests == []

    @pytest.mark.asyncio
    async def test_the_type_is_checked_again_while_reading(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.add_attachment("AAA-1", "login.png", b"<html>", "text/html")

        with pytest.raises(JiraPictureError, match="text/html, which is no picture"):
            await self._read(jira, mime_type="image/png")

    @pytest.mark.asyncio
    async def test_the_size_is_checked_again_while_reading(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.add_attachment("AAA-1", "login.png", b"x" * 5_000_001)

        with pytest.raises(JiraPictureError, match="larger than Jira said"):
            await self._read(jira, size=10)

    @pytest.mark.asyncio
    async def test_an_unreachable_jira_names_only_the_host(self, monkeypatch: pytest.MonkeyPatch):
        jira = _jira(monkeypatch, "cloud")
        jira.add_attachment("AAA-1", "login.png")
        jira.raise_next(httpx.ReadTimeout)

        with pytest.raises(JiraError, match="acme.atlassian.net did not respond"):
            await self._read(jira)
