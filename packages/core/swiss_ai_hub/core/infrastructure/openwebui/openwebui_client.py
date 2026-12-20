import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, cast

import httpx
from pydantic import ValidationError
from scim2_client.engines.httpx import AsyncSCIMClient
from scim2_client.errors import SCIMResponseError
from scim2_models import Context, Email, Group, GroupMember, Resource, SearchRequest, User

from swiss_ai_hub.core.infrastructure.openwebui.access_grant import AccessGrant
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_token_service import OpenWebuiTokenService

logger = logging.getLogger(__name__)

SCIM_BASE_PATH = "/api/v1/scim/v2"
MODELS_ENDPOINT = "/api/v1/models"
KNOWLEDGE_ENDPOINT = "/api/v1/knowledge"

# SCIM list endpoints are paginated; OpenWebUI defaults to a small page size, so a
# bare query returns only the first page. Request this many per page (the server may
# still cap it lower — pagination keys off the response, not this value).
SCIM_PAGE_SIZE = 100

# Backstop so a server that ignores startIndex can't spin the provisioner forever.
MAX_SCIM_PAGES = 10_000

# Backstop so a server that ignores the page parameter can't spin the provisioner forever.
MODELS_MAX_PAGES = 10_000
KNOWLEDGE_MAX_PAGES = 10_000


def _raise_with_detail(response: httpx.Response) -> None:
    """OpenWebUI names the real cause in the response body (e.g. MODEL_ID_TAKEN behind a 401),
    which a bare ``raise_for_status`` discards."""
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exception:
        exception.add_note(response.text)
        raise


class OpenWebuiClient:
    def __init__(self, base_url: str, secret_key: str, scim_token: str, service_account_id: str) -> None:
        self._base_url = base_url.rstrip("/")
        self._secret_key = secret_key
        self._scim_token = scim_token
        self._service_account_id = service_account_id

    @asynccontextmanager
    async def scim_session(self) -> AsyncIterator[AsyncSCIMClient]:
        async with httpx.AsyncClient(
            base_url=f"{self._base_url}{SCIM_BASE_PATH}",
            headers={"Authorization": f"Bearer {self._scim_token}"},
            timeout=30.0,
        ) as http:
            scim = AsyncSCIMClient(
                http,
                resource_models=[Group, User],
                check_response_payload=True,
                check_response_content_type=True,
            )
            scim.register_naive_resource_types()
            yield scim

    @property
    def _jwt_headers(self) -> dict[str, str]:
        token = OpenWebuiTokenService.generate_token(self._secret_key, user_id=self._service_account_id)
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    async def _query_all[R: Resource](
        client: AsyncSCIMClient, model: type[R], parse: Callable[[dict[str, Any]], R | None]
    ) -> list[R]:
        """Returns every resource of ``model``, following SCIM pagination.

        ``client.query(model)`` returns a single page, and OpenWebUI's SCIM default
        page size is small — so a bare query silently drops every resource past the
        first page (e.g. users/groups never get synced once the directory grows).
        Loop on ``startIndex`` until every resource is retrieved.

        Termination keys off the server's reported ``itemsPerPage``/``totalResults``,
        not our requested ``count``: the server may cap the page size below what we
        ask, so ``len(batch) < SCIM_PAGE_SIZE`` would stop early and drop the rest.

        Pages are read unvalidated and ``parse`` validates each resource, because
        validating the whole ``ListResponse`` lets one bad resource fail the page for all.
        """
        results: list[R] = []
        start = 1
        for _ in range(MAX_SCIM_PAGES):
            page = cast(
                dict[str, Any],
                await client.query(
                    model,
                    search_request=SearchRequest(start_index=start, count=SCIM_PAGE_SIZE),
                    check_response_payload=False,
                ),
            )
            batch = page.get("Resources") or []
            results.extend(resource for resource in map(parse, batch) if resource is not None)
            total = page.get("totalResults")
            if total is not None and start - 1 + len(batch) >= total:
                break
            # Server-reported page size — fall back to the batch length if absent.
            page_size = page.get("itemsPerPage") or len(batch)
            if not batch or len(batch) < page_size:
                break
            start += len(batch)
        else:
            raise RuntimeError(f"SCIM pagination for {model.__name__} exceeded {MAX_SCIM_PAGES} pages")
        return results

    @staticmethod
    def _parse_group(payload: dict[str, Any]) -> Group:
        return Group.model_validate(payload, scim_ctx=Context.RESOURCE_QUERY_RESPONSE)

    @staticmethod
    def _parse_user(payload: dict[str, Any]) -> User | None:
        """Keeps a user whose only invalid attribute is its emails, without them, and skips any other invalid user.

        scim2-models rejects special-use domains such as ``.local``, which on-premises directories use, and one such
        user used to abort the group sync for everyone. The sync matches users by ``userName`` and ``externalId``, so
        the user keeps their groups without the emails; that is routine for such directories, hence INFO.
        """
        try:
            return User.model_validate(payload, scim_ctx=Context.RESOURCE_QUERY_RESPONSE)
        except ValidationError as error:
            if any(detail["loc"][:1] != ("emails",) for detail in error.errors()):
                logger.warning(
                    "OpenWebUI user %s (userName=%s) skipped, its SCIM resource is invalid: %s",
                    payload.get("id"),
                    payload.get("userName"),
                    error,
                )
                return None
        without_emails = {key: value for key, value in payload.items() if key != "emails"}
        user = User.model_validate(without_emails, scim_ctx=Context.RESOURCE_QUERY_RESPONSE)
        logger.info(
            "OpenWebUI user %s (userName=%s) kept without its emails, which SCIM rejects", user.id, user.user_name
        )
        return user

    # ------------------------------------------------------------------
    # Group methods (SCIM 2.0 via scim2-client)
    # ------------------------------------------------------------------

    async def list_groups(self, scim: AsyncSCIMClient | None = None) -> list[Group]:
        if scim:
            return await self._query_all(scim, Group, self._parse_group)
        async with self.scim_session() as s:
            return await self._query_all(s, Group, self._parse_group)

    async def create_group(self, name: str, scim: AsyncSCIMClient | None = None) -> Group:
        """Creates a group, or returns the existing one if a group with this display name already exists.

        OpenWebUI/SCIM does not enforce unique display names, so a blind create can produce duplicate
        same-named groups (which breaks role-to-group sync). This makes creation idempotent.
        """

        async def _create(client: AsyncSCIMClient) -> Group:
            for group in await self._query_all(client, Group, self._parse_group):
                if group.display_name == name:
                    logger.warning(
                        "OpenWebUI group '%s' already exists (id=%s); reusing it instead of creating a duplicate",
                        name,
                        group.id,
                    )
                    return group
            return await client.create(Group(display_name=name))

        if scim:
            return await _create(scim)
        async with self.scim_session() as s:
            return await _create(s)

    async def delete_group(self, group_id: str, scim: AsyncSCIMClient | None = None) -> None:
        if scim:
            await scim.delete(Group, group_id)
            return
        async with self.scim_session() as s:
            await s.delete(Group, group_id)

    async def update_group_members(
        self, group_id: str, user_ids: list[str], scim: AsyncSCIMClient | None = None
    ) -> None:
        async def _update(client: AsyncSCIMClient) -> None:
            group = await client.query(Group, id=group_id)
            group.members = [GroupMember(value=uid) for uid in user_ids]
            await client.replace(group)

        if scim:
            await _update(scim)
        else:
            async with self.scim_session() as s:
                await _update(s)

    # ------------------------------------------------------------------
    # User methods (SCIM 2.0 via scim2-client)
    # ------------------------------------------------------------------

    async def list_users(self, scim: AsyncSCIMClient | None = None) -> list[User]:
        if scim:
            return await self._query_all(scim, User, self._parse_user)
        async with self.scim_session() as s:
            return await self._query_all(s, User, self._parse_user)

    async def create_user(
        self, email: str, display_name: str, external_id: str, scim: AsyncSCIMClient | None = None
    ) -> User:
        """Creates an OpenWebUI account ahead of the user's first chat, or returns the one that already exists.

        OpenWebUI answers 409 with a non-SCIM body, which scim2-client only surfaces as a generic
        ``SCIMResponseError``, so the existing account is looked up before the error is re-raised. The
        lookup goes by ``external_id`` (the Keycloak ``sub``) first: OpenWebUI matches it against the OAuth
        sub too, so it finds both an account a concurrent chat login just created and one whose email
        changed in Keycloak afterwards — OpenWebUI never updates the email on login, so an email lookup
        alone would miss the latter on every sync and abort the group sync for all users.
        """

        async def _create(client: AsyncSCIMClient) -> User:
            user = User(
                user_name=email,
                external_id=external_id,
                display_name=display_name,
                emails=[Email(value=email, primary=True)],
                active=True,
            )
            try:
                created = await client.create(user)
            except SCIMResponseError:
                existing = await self._find_first_user(
                    client, f'externalId eq "{external_id}"'
                ) or await self._find_first_user(client, f'userName eq "{email}"')
                if existing is None:
                    raise
                logger.info(
                    "OpenWebUI account for '%s' already exists (id=%s, userName=%s); reusing it",
                    email,
                    existing.id,
                    existing.user_name,
                )
                return existing
            logger.info("OpenWebUI: Provisioned account for '%s' (id=%s)", email, created.id)
            return created

        if scim:
            return await _create(scim)
        async with self.scim_session() as s:
            return await _create(s)

    @classmethod
    async def _find_first_user(cls, client: AsyncSCIMClient, scim_filter: str) -> User | None:
        page = cast(
            dict[str, Any],
            await client.query(User, search_request=SearchRequest(filter=scim_filter), check_response_payload=False),
        )
        users = (cls._parse_user(resource) for resource in page.get("Resources") or [])
        return next((user for user in users if user is not None), None)

    # ------------------------------------------------------------------
    # Model methods (proprietary API + JWT auth)
    # ------------------------------------------------------------------

    async def list_models(self, http: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Returns every workspace model, following OpenWebUI's page-based pagination.

        OpenWebUI caps ``/models/list`` at a fixed server-side page size (30) with no way to
        raise it, so a bare GET silently drops every model past the first page — the provisioner
        then re-creates existing models and never reconciles grants for the rest. The explicit
        ``order_by`` narrows that: the server only orders implicitly when its access filter is
        empty, so paging over an unordered result set can repeat and drop rows outright.

        ``created_at`` is not unique, though, so ties can still shuffle between two OFFSET queries
        and hand the same row back twice. Accumulating by id absorbs that — and, crucially, keeps
        the ``total`` check counting *distinct* models: against a raw running count a repeat would
        satisfy it early and silently strip whichever row the repeat displaced. Drops need a stable
        server-side tiebreaker to prevent, so a short final result is reported rather than hidden.

        Termination keys off the server's reported ``total`` (counted before pagination), with
        an empty page as fallback — never a short page, since the server's page size is not ours
        to assume across versions.
        """
        by_id: dict[str, dict[str, Any]] = {}
        total: int | None = None
        page = 1
        for _ in range(MODELS_MAX_PAGES):
            response = await http.get(
                f"{self._base_url}{MODELS_ENDPOINT}/list",
                headers=self._jwt_headers,
                params={"page": page, "order_by": "created_at", "direction": "desc"},
            )
            _raise_with_detail(response)
            data = response.json()
            if isinstance(data, list):
                return data
            items = data.get("items", [])
            for item in items:
                by_id.setdefault(item["id"], item)
            total = data.get("total")
            if total is not None and len(by_id) >= total:
                break
            if not items:
                break
            page += 1
        else:
            raise RuntimeError(f"OpenWebUI model pagination exceeded {MODELS_MAX_PAGES} pages")

        if total is not None and len(by_id) < total:
            logger.warning(
                f"OpenWebUI reported total={total} models but pagination yielded {len(by_id)} distinct ones; "
                f"rows were dropped (unstable sort on the non-unique created_at key)"
            )
        return list(by_id.values())

    async def list_base_models(self, http: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Lists registry entries that override a raw provider model (``base_model_id`` unset).

        ``list_models`` cannot see these: OpenWebUI's search filters on ``base_model_id != None``, so
        base-model overrides are invisible to it — and to the workspace UI that renders it.
        """
        response = await http.get(f"{self._base_url}{MODELS_ENDPOINT}/base", headers=self._jwt_headers)
        _raise_with_detail(response)
        return response.json()

    async def create_model(self, http: httpx.AsyncClient, model_data: dict[str, Any]) -> dict[str, Any]:
        """Creates a model, or updates the existing one if the id is already registered.

        Concurrent syncs can race the list→create window, and OpenWebUI signals a taken id with
        HTTP 401 MODEL_ID_TAKEN — the same status as a genuine permission denial, so the body's
        ``detail`` is inspected rather than the status code. Falling back to update reconciles
        name/meta/base_model_id and leaves access grants to ``update_model_access``.
        """
        model_data.setdefault("params", {})
        response = await http.post(
            f"{self._base_url}{MODELS_ENDPOINT}/create",
            headers=self._jwt_headers,
            json=model_data,
        )
        if response.is_success:
            return response.json()
        if "already registered" in self._error_detail(response):
            logger.warning(
                "OpenWebUI model '%s' already exists; updating it instead of creating a duplicate",
                model_data["id"],
            )
            return await self.update_model(http, model_data)
        _raise_with_detail(response)
        return response.json()

    @staticmethod
    def _error_detail(response: httpx.Response) -> str:
        try:
            data = response.json()
        except ValueError:
            return response.text
        return data.get("detail", "") if isinstance(data, dict) else response.text

    async def update_model(self, http: httpx.AsyncClient, model_data: dict[str, Any]) -> dict[str, Any]:
        model_data.setdefault("params", {})
        response = await http.post(
            f"{self._base_url}{MODELS_ENDPOINT}/model/update",
            headers=self._jwt_headers,
            json=model_data,
        )
        _raise_with_detail(response)
        return response.json()

    async def delete_model(self, http: httpx.AsyncClient, model_id: str) -> None:
        response = await http.post(
            f"{self._base_url}{MODELS_ENDPOINT}/model/delete",
            headers=self._jwt_headers,
            json={"id": model_id},
        )
        _raise_with_detail(response)

    async def update_retrieval_config(self, http: httpx.AsyncClient, settings: dict[str, Any]) -> None:
        """Partial update: OpenWebUI keeps every retrieval setting the form leaves out."""
        response = await http.post(
            f"{self._base_url}/api/v1/retrieval/config/update",
            headers=self._jwt_headers,
            json=settings,
        )
        _raise_with_detail(response)

    async def get_model(self, http: httpx.AsyncClient, model_id: str) -> dict[str, Any]:
        response = await http.get(
            f"{self._base_url}{MODELS_ENDPOINT}/model",
            headers=self._jwt_headers,
            params={"id": model_id},
        )
        _raise_with_detail(response)
        return response.json()

    async def update_model_access(
        self,
        http: httpx.AsyncClient,
        model_id: str,
        access_grants: list[AccessGrant],
    ) -> dict[str, Any]:
        """Replaces the model's grants; an empty list clears them.

        Since OpenWebUI 0.12.4, ``/model/update`` ignores ``access_grants``, so a revoked grant sent there survives
        without an error. The dedicated endpoint applies them on every version we run.
        """
        response = await http.post(
            f"{self._base_url}{MODELS_ENDPOINT}/model/access/update",
            headers=self._jwt_headers,
            json={"id": model_id, "access_grants": [g.model_dump() for g in access_grants]},
        )
        _raise_with_detail(response)
        return response.json()

    async def list_own_knowledge(self, http: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Every knowledge entry the service account created, with its access grants.

        Ordered by creation with OpenWebUI's id tiebreaker, so paging is stable while the sync runs; it ends on the
        reported total or an empty page, never on a short one, as ``list_models`` does.
        """
        by_id: dict[str, dict[str, Any]] = {}
        for page in range(1, KNOWLEDGE_MAX_PAGES + 1):
            response = await http.get(
                f"{self._base_url}{KNOWLEDGE_ENDPOINT}/search",
                headers=self._jwt_headers,
                params={"view_option": "created", "order_by": "created_at", "direction": "asc", "page": page},
            )
            _raise_with_detail(response)
            data = response.json()
            items = data.get("items", [])
            for item in items:
                by_id.setdefault(item["id"], item)
            if not items or len(by_id) >= data.get("total", 0):
                return list(by_id.values())
        raise RuntimeError(f"OpenWebUI knowledge pagination exceeded {KNOWLEDGE_MAX_PAGES} pages")

    async def create_knowledge(
        self, http: httpx.AsyncClient, name: str, description: str, access_grants: list[AccessGrant]
    ) -> dict[str, Any]:
        response = await http.post(
            f"{self._base_url}{KNOWLEDGE_ENDPOINT}/create",
            headers=self._jwt_headers,
            json={"name": name, "description": description, "access_grants": [g.model_dump() for g in access_grants]},
        )
        _raise_with_detail(response)
        return response.json()

    async def update_knowledge(self, http: httpx.AsyncClient, knowledge_id: str, name: str, description: str) -> None:
        """Replaces name and description and keeps the grants, which ``update_knowledge_access`` owns.

        OpenWebUI embeds the name and description again on every call, so a grant-only change should not come here.
        """
        response = await http.post(
            f"{self._base_url}{KNOWLEDGE_ENDPOINT}/{knowledge_id}/update",
            headers=self._jwt_headers,
            json={"name": name, "description": description},
        )
        _raise_with_detail(response)

    async def update_knowledge_access(
        self, http: httpx.AsyncClient, knowledge_id: str, access_grants: list[AccessGrant]
    ) -> None:
        """Replaces the entry's grants; an empty list clears them. Same reason as ``update_model_access``."""
        response = await http.post(
            f"{self._base_url}{KNOWLEDGE_ENDPOINT}/{knowledge_id}/access/update",
            headers=self._jwt_headers,
            json={"access_grants": [g.model_dump() for g in access_grants]},
        )
        _raise_with_detail(response)

    async def delete_knowledge(self, http: httpx.AsyncClient, knowledge_id: str) -> None:
        response = await http.delete(
            f"{self._base_url}{KNOWLEDGE_ENDPOINT}/{knowledge_id}/delete", headers=self._jwt_headers
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            return
        _raise_with_detail(response)
