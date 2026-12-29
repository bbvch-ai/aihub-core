"""Whole tickets with the parts asked for, and the pictures they show.

Data Center is simulated from its API description only; no server was available to check it against.
"""

from collections.abc import AsyncIterator, Collection
from contextlib import asynccontextmanager
from typing import Any

import pytest

from swiss_ai_hub.core.jira.jira_connection_config import JiraConnectionConfig
from swiss_ai_hub.core.jira.jira_picture_error import JiraPictureError
from swiss_ai_hub.core.jira.jira_search_session import JiraSearchSession
from swiss_ai_hub.core.jira.jira_ticket_details import JiraTicketDetails
from swiss_ai_hub.core.jira.jira_ticket_part import JiraTicketPart
from swiss_ai_hub.core.jira.jira_ticket_search import JiraTicketSearch
from swiss_ai_hub.core.jira.jira_too_many_tickets_error import JiraTooManyTicketsError
from swiss_ai_hub.core.jira.tests.unit.fake_jira import FakeJira

_EDITIONS = ["cloud", "data_center"]
_ANNA = {"accountId": "a-1", "name": "ameier", "displayName": "Anna Meier"}


@pytest.fixture(autouse=True)
def _no_internal_host_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JIRA_ALLOWED_PRIVATE_HOSTS", "")


@pytest.fixture(params=_EDITIONS)
def jira(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    return _fake(monkeypatch, request.param)


@pytest.fixture
def cloud(monkeypatch: pytest.MonkeyPatch) -> FakeJira:
    return _fake(monkeypatch, "cloud")


def _fake(monkeypatch: pytest.MonkeyPatch, deployment: str) -> FakeJira:
    site = "https://acme.atlassian.net" if deployment == "cloud" else "https://jira.acme.ch/jira"
    jira = FakeJira(deployment=deployment, site=site, page_size=2)
    jira.projects = {"AAA", "BBB"}
    jira.install(monkeypatch)
    return jira


@asynccontextmanager
async def _session(jira: FakeJira) -> AsyncIterator[JiraSearchSession]:
    connection = JiraConnectionConfig(
        base_url=jira.site, deployment=jira.deployment, email="bot@acme.test", api_token="s3cret-token"
    )
    async with JiraTicketSearch.session(connection, ["AAA"]) as session:
        jira.requests.clear()
        yield session


async def _read(
    jira: FakeJira, *keys: str, include: Collection[JiraTicketPart] = (), clauses: Collection[str] = ()
) -> list[JiraTicketDetails]:
    async with _session(jira) as session:
        return await session.details(keys, list(clauses), include)


def _show(jira: FakeJira, key: str, attachment_id: str) -> None:
    source = jira.picture_source(attachment_id)
    jira.hit_of(key)["renderedFields"]["description"] = f'<p>See <img src="{source}"></p>'


class TestDefault:
    @pytest.mark.asyncio
    async def test_the_fields_and_the_numbers_of_what_is_not_loaded(self, jira: FakeJira):
        jira.add_issue("BBB-1")
        jira.add_issue("AAA-2")
        jira.add_issue(
            "AAA-1",
            parent=jira.embedded("AAA-2"),
            subtasks=[jira.embedded("AAA-2")],
            issuelinks=[
                {"type": {"inward": "is blocked by", "outward": "blocks"}, "outwardIssue": jira.embedded("BBB-1")}
            ],
            priority={"name": "High"},
        )
        jira.add_attachment("AAA-1", "plan.pdf", mime_type="application/pdf")
        for number in range(25):
            jira.add_comment("AAA-1", f"Comment {number}")

        [ticket] = await _read(jira, "AAA-1")

        assert (ticket.key, ticket.overview.priority, ticket.overview.done) == ("AAA-1", "High", False)
        assert ticket.description == "## Description\n\nRendered text of AAA-1"
        assert [attachment.filename for attachment in ticket.attachments] == ["plan.pdf"]
        assert (ticket.comments, ticket.related, ticket.epic_tickets, ticket.history) == (None, None, None, None)
        assert (ticket.comment_count, ticket.link_count, ticket.subtask_count, ticket.has_parent) == (25, 1, 1, True)
        with pytest.raises(LookupError):
            _ = ticket.overview.history

    @pytest.mark.asyncio
    async def test_no_further_request_is_made(self, jira: FakeJira):
        jira.add_issue("AAA-1", issuetype={"name": "Epic", "hierarchyLevel": 1})
        jira.add_comment("AAA-1", "Hello")

        await _read(jira, "AAA-1")

        assert not [r for r in jira.requests if "changelog" in str(r.url) or "/comment" in r.url.path]
        assert not [jql for jql in jira.sent_jql() if "parent in" in jql]

    @pytest.mark.asyncio
    async def test_the_wiki_text_stands_in_when_jira_rendered_nothing(self, jira: FakeJira):
        jira.add_issue("AAA-1")["renderedFields"]["description"] = None

        [ticket] = await _read(jira, "AAA-1")

        assert ticket.description == "h2. Raw wiki text of AAA-1"

    @pytest.mark.asyncio
    async def test_only_tickets_of_the_scope_are_read(self, jira: FakeJira):
        jira.add_issue("AAA-1", labels=["x"])
        jira.add_issue("AAA-2")
        jira.add_issue("BBB-1", labels=["x"])

        tickets = await _read(jira, "BBB-1", "AAA-2", "AAA-404", "AAA-1", clauses=["labels = x"])

        assert [ticket.key for ticket in tickets] == ["AAA-1"]
        assert all('project in ("AAA") AND (labels = x)' in jql for jql in jira.sent_jql())


class TestComments:
    @pytest.mark.asyncio
    async def test_embedded_comments_need_no_request_and_come_newest_first(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.add_comment("AAA-1", "First", "2026-01-05T08:00:00.000+0000", _ANNA)
        jira.add_comment("AAA-1", "Second", "2026-07-05T08:00:00.000+0000")

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.COMMENTS])

        assert ticket.comments is not None
        assert [(comment.text, comment.created.hour) for comment in ticket.comments] == [("Second", 10), ("First", 9)]
        assert ticket.comments[0].author is None
        assert ticket.comments[1].author is not None
        assert ticket.comments[1].author.name == "Anna Meier"
        assert not [request for request in jira.requests if request.url.path.endswith("/comment")]

    @pytest.mark.asyncio
    async def test_more_than_the_search_embeds_are_read_from_the_ticket(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.page_size = 100
        for number in range(25):
            jira.add_comment("AAA-1", f"Comment {number}", f"2026-07-05T08:{number:02}:00.000+0000")

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.COMMENTS])

        assert [comment.text for comment in ticket.comments or []] == [f"Comment {n}" for n in reversed(range(25))]

    @pytest.mark.asyncio
    async def test_comments_that_could_not_be_read_show_in_the_count(self, cloud: FakeJira):
        cloud.add_issue("AAA-1")
        for number in range(25):
            cloud.add_comment("AAA-1", f"Comment {number}")

        async with _session(cloud) as session:
            client = session._client
            read_all = client.comments

            async def without_the_last_three(key: str) -> list[dict[str, Any]]:
                return (await read_all(key))[:22]

            client.comments = without_the_last_three  # type: ignore[method-assign]
            [ticket] = await session.details(["AAA-1"], [], [JiraTicketPart.COMMENTS])

        assert (len(ticket.comments or []), ticket.comment_count) == (22, 25)

    @pytest.mark.asyncio
    async def test_internal_and_restricted_comments_are_included(self, jira: FakeJira):
        """Unlike in the sync pipeline: whoever may use the agent sees what its account sees."""
        jira.add_issue("AAA-1")
        jira.add_comment("AAA-1", "Internal", jsdPublic=False)
        jira.add_comment("AAA-1", "Restricted", visibility={"type": "role", "value": "Developers"})

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.COMMENTS])

        assert {comment.text for comment in ticket.comments or []} == {"Internal", "Restricted"}


class TestRelated:
    @pytest.mark.asyncio
    async def test_a_ticket_of_another_project_is_named_but_never_asked_for(self, jira: FakeJira):
        jira.add_issue("BBB-1", summary="Outside", status={"name": "Closed"}, issuetype={"name": "Bug"})
        jira.add_issue("AAA-2", summary="Inside")
        link = {"inward": "is blocked by", "outward": "blocks"}
        jira.add_issue(
            "AAA-1",
            parent=jira.embedded("AAA-2"),
            issuelinks=[
                {"type": link, "inwardIssue": jira.embedded("BBB-1")},
                {"type": link, "outwardIssue": jira.embedded("AAA-2")},
            ],
        )

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.RELATED])

        assert [(other.relation, other.key, other.in_permitted_project) for other in ticket.related or []] == [
            ("parent", "AAA-2", True),
            ("is blocked by", "BBB-1", False),
            ("blocks", "AAA-2", True),
        ]
        outside = (ticket.related or [])[1]
        assert (outside.summary, outside.issue_type, outside.status and outside.status.name) == (
            "Outside",
            "Bug",
            "Closed",
        )
        assert not [request for request in jira.requests if "BBB-1" in str(request.url)]

    @pytest.mark.asyncio
    async def test_a_ticket_related_to_nothing_has_an_empty_list(self, jira: FakeJira):
        jira.add_issue("AAA-1")

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.RELATED])

        assert (ticket.related, ticket.epic_tickets, ticket.is_epic) == ([], None, False)

    @pytest.mark.asyncio
    async def test_the_tickets_of_an_epic_are_searched_within_the_scope(self, cloud: FakeJira):
        epic: dict[str, Any] = {"issuetype": {"name": "Epic", "hierarchyLevel": 1}, "labels": ["x"]}
        cloud.add_issue("AAA-1", **epic)
        cloud.add_issue("AAA-2", **epic)
        cloud.add_issue("AAA-3", parent=cloud.embedded("AAA-1"), labels=["x"], status={"name": "Done"})
        cloud.add_issue("AAA-4", parent=cloud.embedded("AAA-1"))
        cloud.add_issue("BBB-1", parent=cloud.embedded("AAA-1"), labels=["x"])

        first, second = await _read(cloud, "AAA-1", "AAA-2", include=[JiraTicketPart.RELATED], clauses=["labels = x"])

        assert [child.key for child in first.epic_tickets or []] == ["AAA-3"]
        assert (first.is_epic, second.epic_tickets) == (True, [])
        assert len([jql for jql in cloud.sent_jql() if "parent in" in jql]) == 1

    @pytest.mark.asyncio
    async def test_epics_that_hold_too_many_tickets_are_named(self, cloud: FakeJira, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(JiraSearchSession, "MOST_TICKETS_OF_EPICS", 2)
        cloud.add_issue("AAA-1", issuetype={"name": "Epic", "hierarchyLevel": 1})
        for number in (2, 3, 4):
            cloud.add_issue(f"AAA-{number}", parent=cloud.embedded("AAA-1"))

        with pytest.raises(JiraTooManyTicketsError, match="in AAA-1; read without related") as refused:
            await _read(cloud, "AAA-1", "AAA-2", include=[JiraTicketPart.RELATED])

        assert (refused.value.epics, refused.value.limit) == (["AAA-1"], 2)
        assert len(await _read(cloud, "AAA-1", "AAA-2")) == 2

    @pytest.mark.asyncio
    async def test_data_center_never_says_what_an_epic_holds(self, monkeypatch: pytest.MonkeyPatch):
        jira = _fake(monkeypatch, "data_center")
        jira.add_issue("AAA-1", issuetype={"name": "Epic", "subtask": False})

        [ticket] = await _read(jira, "AAA-1", include=[JiraTicketPart.RELATED])

        assert (ticket.is_epic, ticket.epic_tickets) == (False, None)


class TestHistory:
    @pytest.mark.asyncio
    async def test_the_whole_history_newest_first(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.add_issue("AAA-2")
        jira.add_change("AAA-1", "2026-07-06T08:00:00.000+0000", _ANNA, ("status", "To Do", "Done"))
        jira.add_change("AAA-1", "2026-07-05T08:00:00.000+0000", None, ("Attachment", "", "plan.pdf"))

        changed, other = await _read(jira, "AAA-1", "AAA-2", include=[JiraTicketPart.HISTORY])

        assert [entry.changes[0].text for entry in changed.history or []] == [
            "status: To Do → Done",
            "Attachment: (empty) → plan.pdf",
        ]
        assert other.history == []


class TestPictures:
    @pytest.mark.asyncio
    async def test_a_picture_in_the_description_is_marked_and_read(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        shown = jira.add_attachment("AAA-1", "login.png", b"PNG bytes")
        jira.add_attachment("AAA-1", "not-shown.png")
        _show(jira, "AAA-1", shown)

        async with _session(jira) as session:
            [ticket] = await session.details(["AAA-1"], [], [])
            content = await session.picture(ticket, shown)

        assert ticket.description == "See [picture: login.png]"
        assert [picture.filename for picture in ticket.pictures] == ["login.png"]
        assert content == b"PNG bytes"

    @pytest.mark.asyncio
    async def test_a_picture_in_a_comment_counts_only_with_the_comments(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        shown = jira.add_attachment("AAA-1", "error.png")
        jira.add_comment("AAA-1", "!error.png!", html=f'<img src="{jira.picture_source(shown)}">')

        async with _session(jira) as session:
            [without] = await session.details(["AAA-1"], [], [])
            [included] = await session.details(["AAA-1"], [], [JiraTicketPart.COMMENTS])
            with pytest.raises(JiraPictureError):
                await session.picture(without, shown)
            assert await session.picture(included, shown) == b"PNG"

        assert (without.pictures, [picture.id for picture in included.pictures]) == ([], [shown])
        assert [comment.text for comment in included.comments or []] == ["[picture: error.png]"]

    @pytest.mark.asyncio
    async def test_the_picture_of_another_ticket_is_neither_marked_nor_read(self, jira: FakeJira):
        jira.add_issue("AAA-1")
        jira.add_issue("BBB-1")
        jira.add_attachment("AAA-1", "own.png")
        other = jira.add_attachment("BBB-1", "secret.png")
        _show(jira, "AAA-1", other)

        async with _session(jira) as session:
            [ticket] = await session.details(["AAA-1"], [], [])
            jira.requests.clear()
            with pytest.raises(JiraPictureError):
                await session.picture(ticket, other)

        assert (ticket.description, ticket.pictures, jira.requests) == ("See", [], [])
