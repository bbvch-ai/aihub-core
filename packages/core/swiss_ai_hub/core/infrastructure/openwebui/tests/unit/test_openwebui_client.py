import logging
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError
from scim2_models import Context, Group, Resource, User

import swiss_ai_hub.core.infrastructure.openwebui.openwebui_client as openwebui_client_module
from swiss_ai_hub.core.infrastructure.openwebui.access_grant import AccessGrant
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_client import SCIM_PAGE_SIZE, OpenWebuiClient

BASE_URL = "http://open-webui:8080"
SECRET_KEY = "test-secret-key-for-jwt-signing"
SERVICE_ACCOUNT_ID = "00000000-0000-4000-a000-000000000001"


SCIM_TOKEN = "test-scim-token"


@pytest.fixture
def owui_client() -> OpenWebuiClient:
    return OpenWebuiClient(
        base_url=BASE_URL,
        secret_key=SECRET_KEY,
        scim_token=SCIM_TOKEN,
        service_account_id=SERVICE_ACCOUNT_ID,
    )


def _response(status_code: int = 200, json_data: dict | list | None = None) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=json_data if json_data is not None else {},
        request=httpx.Request("GET", f"{BASE_URL}/test"),
    )


HR_READ = AccessGrant(principal_type="group", principal_id="g-hr", permission="read")


class TestUpdateModelAccess:
    """Since OpenWebUI 0.12.4 the model update ignores grants, so a revoke sent there would leave access in place."""

    @pytest.mark.asyncio
    async def test_grants_go_to_the_access_endpoint(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(json_data={"id": "m1"})

        result = await owui_client.update_model_access(mock_client, "m1", [HR_READ])

        assert result == {"id": "m1"}
        mock_client.get.assert_not_awaited()
        call_args = mock_client.post.call_args
        assert call_args.args[0] == f"{BASE_URL}/api/v1/models/model/access/update"
        assert call_args.kwargs["json"] == {"id": "m1", "access_grants": [HR_READ.model_dump()]}

    @pytest.mark.asyncio
    async def test_clears_access_when_no_grants(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(json_data={"id": "m1"})

        await owui_client.update_model_access(mock_client, "m1", [])

        assert mock_client.post.call_args.kwargs["json"]["access_grants"] == []


class TestUpdateKnowledge:
    @pytest.mark.asyncio
    async def test_renaming_sends_no_grants(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response()

        await owui_client.update_knowledge(mock_client, "k1", "HR / Policies", "Company policies")

        call_args = mock_client.post.call_args
        assert call_args.args[0] == f"{BASE_URL}/api/v1/knowledge/k1/update"
        assert call_args.kwargs["json"] == {"name": "HR / Policies", "description": "Company policies"}

    @pytest.mark.asyncio
    async def test_grants_go_to_the_access_endpoint(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response()

        await owui_client.update_knowledge_access(mock_client, "k1", [])

        call_args = mock_client.post.call_args
        assert call_args.args[0] == f"{BASE_URL}/api/v1/knowledge/k1/access/update"
        assert call_args.kwargs["json"] == {"access_grants": []}


class TestUpdateModel:
    @pytest.mark.asyncio
    async def test_posts_model_data_to_update_endpoint(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(json_data={"id": "m1", "name": "New Name"})

        result = await owui_client.update_model(mock_client, {"id": "m1", "name": "New Name"})
        assert result == {"id": "m1", "name": "New Name"}

        call_args = mock_client.post.call_args
        assert call_args.args[0].endswith("/api/v1/models/model/update")
        assert call_args.kwargs["json"]["name"] == "New Name"
        assert call_args.kwargs["json"]["params"] == {}

    @pytest.mark.asyncio
    async def test_raises_on_server_error(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(status_code=500)

        with pytest.raises(httpx.HTTPStatusError):
            await owui_client.update_model(mock_client, {"id": "m1", "name": "New Name"})


def _model_pages(pages: list[list[dict]], *, total: int | None = -1) -> list[httpx.Response]:
    """One paginated ``/models/list`` response per page; ``total`` defaults to the overall count,
    pass ``None`` to simulate a server that omits it."""
    overall = sum(len(p) for p in pages)
    return [_response(json_data={"items": page, "total": overall if total == -1 else total}) for page in pages]


class TestListModels:
    @pytest.mark.asyncio
    async def test_single_page_below_cap_needs_one_request(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages([[{"id": f"m{i}"} for i in range(6)]])

        result = await owui_client.list_models(mock_client)

        assert len(result) == 6
        assert mock_client.get.await_count == 1

    @pytest.mark.asyncio
    async def test_follows_all_pages(self, owui_client: OpenWebuiClient) -> None:
        pages = [
            [{"id": f"m{i}"} for i in range(30)],
            [{"id": f"m{i}"} for i in range(30, 60)],
            [{"id": f"m{i}"} for i in range(60, 65)],
        ]
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages(pages)

        result = await owui_client.list_models(mock_client)

        assert [m["id"] for m in result] == [f"m{i}" for i in range(65)]
        assert mock_client.get.await_count == 3
        for call, expected_page in zip(mock_client.get.await_args_list, (1, 2, 3), strict=True):
            params = call.kwargs["params"]
            assert params["page"] == expected_page
            assert params["order_by"] == "created_at"
            assert params["direction"] == "desc"

    @pytest.mark.asyncio
    async def test_stops_at_exact_page_multiple(self, owui_client: OpenWebuiClient) -> None:
        pages = [[{"id": f"m{i}"} for i in range(30)], [{"id": f"m{i}"} for i in range(30, 60)]]
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages(pages)

        result = await owui_client.list_models(mock_client)

        assert len(result) == 60
        assert mock_client.get.await_count == 2

    @pytest.mark.asyncio
    async def test_missing_total_stops_on_empty_page(self, owui_client: OpenWebuiClient) -> None:
        pages = [[{"id": f"m{i}"} for i in range(30)], [{"id": f"m{i}"} for i in range(30, 60)], []]
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages(pages, total=None)

        result = await owui_client.list_models(mock_client)

        assert len(result) == 60
        assert mock_client.get.await_count == 3

    @pytest.mark.asyncio
    async def test_backstop_raises_when_pagination_never_terminates(
        self, owui_client: OpenWebuiClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(openwebui_client_module, "MODELS_MAX_PAGES", 3)
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.return_value = _response(json_data={"items": [{"id": "m"}] * 30, "total": None})

        with pytest.raises(RuntimeError, match="pagination exceeded"):
            await owui_client.list_models(mock_client)

    @pytest.mark.asyncio
    async def test_list_models_handles_bare_list_response(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.return_value = _response(json_data=[{"id": "m1"}])

        result = await owui_client.list_models(mock_client)

        assert result == [{"id": "m1"}]
        assert mock_client.get.await_count == 1

    @pytest.mark.asyncio
    async def test_repeated_row_is_returned_once_and_does_not_end_pagination_early(
        self, owui_client: OpenWebuiClient
    ) -> None:
        """``created_at`` is not unique, so ties can reshuffle between OFFSET queries and repeat a row.

        Counting raw rows against ``total`` would satisfy the check one row short and silently strip
        whichever model the repeat displaced — here, m59 on the last page.
        """
        pages = [
            [{"id": f"m{i}"} for i in range(30)],
            [{"id": "m29"}] + [{"id": f"m{i}"} for i in range(30, 59)],
            [{"id": "m59"}],
        ]
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages(pages, total=60)

        result = await owui_client.list_models(mock_client)

        assert [m["id"] for m in result] == [f"m{i}" for i in range(60)]
        assert mock_client.get.await_count == 3

    @pytest.mark.asyncio
    async def test_dropped_rows_are_reported_rather_than_hidden(
        self, owui_client: OpenWebuiClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A drop needs a stable server-side tiebreaker to prevent, so the gap is surfaced instead."""
        pages = [[{"id": f"m{i}"} for i in range(30)], [{"id": f"m{i}"} for i in range(30, 60)], []]
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = _model_pages(pages, total=61)

        with caplog.at_level(logging.WARNING):
            result = await owui_client.list_models(mock_client)

        assert len(result) == 60
        assert "total=61" in caplog.text
        assert "60 distinct" in caplog.text


MODEL_ID_TAKEN_DETAIL = "Uh-oh! This model id is already registered. Please choose another model id string."


class TestCreateModelIdempotent:
    @pytest.mark.asyncio
    async def test_falls_back_to_update_when_model_id_taken(
        self, owui_client: OpenWebuiClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.side_effect = [
            _response(status_code=401, json_data={"detail": MODEL_ID_TAKEN_DETAIL}),
            _response(json_data={"id": "m1", "name": "Updated"}),
        ]

        with caplog.at_level("WARNING"):
            result = await owui_client.create_model(mock_client, {"id": "m1", "name": "Updated"})

        assert result == {"id": "m1", "name": "Updated"}
        assert mock_client.post.await_count == 2
        assert mock_client.post.await_args_list[1].args[0].endswith("/api/v1/models/model/update")
        assert "already exists" in caplog.text

    @pytest.mark.asyncio
    async def test_raises_on_genuine_unauthorized(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(status_code=401, json_data={"detail": "Unauthorized"})

        with pytest.raises(httpx.HTTPStatusError):
            await owui_client.create_model(mock_client, {"id": "m1"})

        assert mock_client.post.await_count == 1


class TestErrorPropagation:
    @pytest.mark.asyncio
    async def test_list_models_raises_on_server_error(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.return_value = _response(status_code=500)

        with pytest.raises(httpx.HTTPStatusError):
            await owui_client.list_models(mock_client)

    @pytest.mark.asyncio
    async def test_create_model_raises_on_validation_error_with_body_attached(
        self, owui_client: OpenWebuiClient
    ) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(status_code=422, json_data={"detail": "field required"})

        with pytest.raises(httpx.HTTPStatusError) as excinfo:
            await owui_client.create_model(mock_client, {"id": "test"})

        assert any("field required" in note for note in excinfo.value.__notes__)

    @pytest.mark.asyncio
    async def test_delete_model_raises_on_not_found(self, owui_client: OpenWebuiClient) -> None:
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.post.return_value = _response(status_code=404)

        with pytest.raises(httpx.HTTPStatusError):
            await owui_client.delete_model(mock_client, "nonexistent")


def _scim_group(display_name: str, group_id: str) -> Group:
    group = Group(display_name=display_name)
    group.id = group_id
    return group


def _scim_user(index: int) -> User:
    user = User(user_name=f"u{index}@example.com")
    user.id = f"owui-{index}"
    return user


def _list_response(
    resources: list[Resource | dict], *, total_results: int | None = -1, items_per_page: int | None = -1
) -> dict:
    """The unvalidated SCIM ListResponse payload `_query_all` reads.

    `total_results`/`items_per_page` default to `len(resources)`; pass `None`
    explicitly to simulate a server that omits them.
    """
    page: dict = {
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
        "Resources": [
            r if isinstance(r, dict) else r.model_dump(scim_ctx=Context.RESOURCE_QUERY_RESPONSE) for r in resources
        ],
    }
    if total_results is not None:
        page["totalResults"] = len(resources) if total_results == -1 else total_results
    if items_per_page is not None:
        page["itemsPerPage"] = len(resources) if items_per_page == -1 else items_per_page
    return page


def _paged_query(pages: list[list]):
    """side_effect returning each page in turn, keyed on the requested startIndex."""
    offsets = {}
    cursor = 1
    for page in pages:
        offsets[cursor] = page
        cursor += len(page)
    total = sum(len(p) for p in pages)
    page_size = max((len(p) for p in pages), default=0)

    async def fake_query(model: type, search_request=None, **kwargs):  # noqa: ANN001
        page = offsets.get(search_request.start_index, [])
        return _list_response(page, total_results=total, items_per_page=page_size)

    return fake_query


class TestCreateGroupIdempotent:
    @pytest.mark.asyncio
    async def test_reuses_existing_group_with_same_name(self, owui_client: OpenWebuiClient) -> None:
        existing = _scim_group("aihub:T:R", "grp-existing")
        scim = AsyncMock()
        scim.query.return_value = _list_response([existing])

        result = await owui_client.create_group("aihub:T:R", scim=scim)

        assert result.id == existing.id
        scim.create.assert_not_called()

    @pytest.mark.asyncio
    async def test_creates_when_no_group_with_that_name_exists(self, owui_client: OpenWebuiClient) -> None:
        created = _scim_group("aihub:T:R", "grp-new")
        scim = AsyncMock()
        scim.query.return_value = _list_response([_scim_group("aihub:Other:Role", "grp-other")])
        scim.create.return_value = created

        result = await owui_client.create_group("aihub:T:R", scim=scim)

        assert result is created
        scim.create.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_dedup_scan_walks_all_pages(self, owui_client: OpenWebuiClient) -> None:
        # Target group lives on the SECOND page; create must still find it, not duplicate.
        page1 = [_scim_group(f"aihub:X:{i}", f"g{i}") for i in range(SCIM_PAGE_SIZE)]
        target = _scim_group("aihub:T:R", "grp-target")
        scim = AsyncMock()
        scim.query.side_effect = _paged_query([page1, [target]])

        result = await owui_client.create_group("aihub:T:R", scim=scim)

        assert result.id == target.id
        scim.create.assert_not_called()
        assert scim.query.await_count == 2


class TestScimPagination:
    @pytest.mark.asyncio
    async def test_list_users_follows_all_pages(self, owui_client: OpenWebuiClient) -> None:
        page1 = [_scim_user(i) for i in range(SCIM_PAGE_SIZE)]
        page2 = [_scim_user(i) for i in range(SCIM_PAGE_SIZE, SCIM_PAGE_SIZE + 25)]
        scim = AsyncMock()
        scim.query.side_effect = _paged_query([page1, page2])

        result = await owui_client.list_users(scim=scim)

        assert len(result) == SCIM_PAGE_SIZE + 25
        assert scim.query.await_count == 2

    @pytest.mark.asyncio
    async def test_list_users_respects_server_capped_page_size(self, owui_client: OpenWebuiClient) -> None:
        # We ask for SCIM_PAGE_SIZE but the server caps each page at 20 (itemsPerPage=20).
        # Termination must follow the server's page size, not our requested count.
        cap = 20
        total = 45
        users = [_scim_user(i) for i in range(total)]
        scim = AsyncMock()

        async def fake_query(model: type, search_request=None, **kwargs):  # noqa: ANN001
            start = search_request.start_index - 1
            return _list_response(users[start : start + cap], total_results=total, items_per_page=cap)

        scim.query.side_effect = fake_query

        result = await owui_client.list_users(scim=scim)

        assert len(result) == total
        assert scim.query.await_count == 3  # 20 + 20 + 5

    @pytest.mark.asyncio
    async def test_list_users_handles_missing_total_results(self, owui_client: OpenWebuiClient) -> None:
        # Server omits totalResults; termination relies on a short page.
        page1 = [_scim_user(i) for i in range(SCIM_PAGE_SIZE)]
        page2 = [_scim_user(i) for i in range(SCIM_PAGE_SIZE, SCIM_PAGE_SIZE + 10)]
        scim = AsyncMock()

        async def fake_query(model: type, search_request=None, **kwargs):  # noqa: ANN001
            page = page1 if search_request.start_index == 1 else page2
            return _list_response(page, total_results=None, items_per_page=SCIM_PAGE_SIZE)

        scim.query.side_effect = fake_query

        result = await owui_client.list_users(scim=scim)

        assert len(result) == SCIM_PAGE_SIZE + 10
        assert scim.query.await_count == 2

    @pytest.mark.asyncio
    async def test_list_groups_stops_on_short_page(self, owui_client: OpenWebuiClient) -> None:
        scim = AsyncMock()
        scim.query.return_value = _list_response([_scim_group("aihub:T:R", "g1")])

        result = await owui_client.list_groups(scim=scim)

        assert len(result) == 1
        assert scim.query.await_count == 1


def _scim_user_payload(user_id: str, email: str) -> dict:
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "id": user_id,
        "userName": email,
        "externalId": f"kc-{user_id}",
        "emails": [{"value": email, "primary": True}],
    }


class TestListUsersToleratesInvalidEmail:
    @pytest.mark.asyncio
    async def test_keeps_special_use_domain_user_without_emails(
        self, owui_client: OpenWebuiClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        scim = AsyncMock()
        scim.query.return_value = _list_response(
            [
                _scim_user_payload("owui-1", "alice@example.com"),
                _scim_user_payload("owui-2", "bob@corp.local"),
                _scim_user_payload("owui-3", "carol@example.com"),
            ]
        )

        with caplog.at_level(logging.INFO, logger=openwebui_client_module.__name__):
            result = await owui_client.list_users(scim=scim)

        assert [(u.id, u.user_name, u.external_id) for u in result] == [
            ("owui-1", "alice@example.com", "kc-owui-1"),
            ("owui-2", "bob@corp.local", "kc-owui-2"),
            ("owui-3", "carol@example.com", "kc-owui-3"),
        ]
        assert result[1].emails is None
        assert result[0].emails[0].value == "alice@example.com"
        assert "owui-2" in caplog.text
        assert "bob@corp.local" in caplog.text

    @pytest.mark.asyncio
    async def test_skips_user_invalid_beyond_its_emails(
        self, owui_client: OpenWebuiClient, caplog: pytest.LogCaptureFixture
    ) -> None:
        broken = _scim_user_payload("owui-2", "bob@example.com") | {"active": "not-a-boolean"}
        scim = AsyncMock()
        scim.query.return_value = _list_response([_scim_user_payload("owui-1", "alice@example.com"), broken])

        with caplog.at_level(logging.WARNING, logger=openwebui_client_module.__name__):
            result = await owui_client.list_users(scim=scim)

        assert [u.id for u in result] == ["owui-1"]
        assert "owui-2" in caplog.text
        assert "skipped" in caplog.text

    @pytest.mark.asyncio
    async def test_stops_on_total_results_although_a_user_was_skipped(self, owui_client: OpenWebuiClient) -> None:
        broken = _scim_user_payload("owui-2", "bob@example.com") | {"active": "not-a-boolean"}
        scim = AsyncMock()
        scim.query.return_value = _list_response(
            [_scim_user_payload("owui-1", "alice@example.com"), broken], items_per_page=SCIM_PAGE_SIZE
        )

        result = await owui_client.list_users(scim=scim)

        assert [u.id for u in result] == ["owui-1"]
        assert scim.query.await_count == 1

    @pytest.mark.asyncio
    async def test_invalid_group_still_fails_the_list(self, owui_client: OpenWebuiClient) -> None:
        """Only users are tolerated: a broken group would make the sync delete or duplicate groups."""
        scim = AsyncMock()
        scim.query.return_value = _list_response(
            [{"schemas": ["urn:ietf:params:scim:schemas:core:2.0:Group"], "displayName": "aihub:T:R"}]
        )

        with pytest.raises(ValidationError):
            await owui_client.list_groups(scim=scim)
