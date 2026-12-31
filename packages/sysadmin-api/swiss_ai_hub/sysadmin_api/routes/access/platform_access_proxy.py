import httpx
from fastapi import HTTPException, Request, status
from swiss_ai_hub.api import (
    AccessCapabilitiesRequest,
    AccessCapabilitiesResponse,
    AccessMatrixResponse,
    AccessPresetDTO,
)

# Forwarded so the *main API* re-authenticates the caller and resolves the same locale — `lang`/`locale`/
# `accept-language` are the hints its I18nMiddleware reads; nothing else (no cookies, host) is passed on.
_FORWARDED_HEADERS = ("authorization", "lang", "locale", "accept-language")
# Bound the server-to-server hop so a slow or hung main API surfaces as an error instead of
# blocking the sysadmin worker until the client gives up.
_TIMEOUT = httpx.Timeout(10.0)
# The matrix enumerates every resource of the instance and evaluates it for several tenants, so it gets more time
# than the catalogue calls.
_MATRIX_TIMEOUT = httpx.Timeout(30.0)


class PlatformAccessProxy:
    """Forwards access-catalog calls from the sysadmin plane to the main platform API.

    The capability and preset catalogs depend on the controllers a deployment actually serves, which
    only the main API knows. The sysadmin plane mounts a subset, so it proxies the caller's request —
    bearer token and locale included — server-to-server, returning whatever the live platform API reports.
    """

    @staticmethod
    async def fetch_capabilities(
        base_url: str, tenant_id: str, request: Request, body: AccessCapabilitiesRequest
    ) -> AccessCapabilitiesResponse:
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=_TIMEOUT) as client:
                response = await client.post(
                    f"/api/v1/{tenant_id}/access/capabilities",
                    json=body.model_dump(),
                    headers=PlatformAccessProxy._forward_headers(request),
                )
                response.raise_for_status()
                return AccessCapabilitiesResponse.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PlatformAccessProxy._gateway_error(error) from error

    @staticmethod
    async def fetch_presets(base_url: str, tenant_id: str, request: Request) -> list[AccessPresetDTO]:
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=_TIMEOUT) as client:
                response = await client.get(
                    f"/api/v1/{tenant_id}/access/presets",
                    headers=PlatformAccessProxy._forward_headers(request),
                )
                response.raise_for_status()
                return [AccessPresetDTO.model_validate(item) for item in response.json()]
        except httpx.HTTPError as error:
            raise PlatformAccessProxy._gateway_error(error) from error

    @staticmethod
    async def fetch_default_tenant_rules(base_url: str, tenant_id: str, request: Request) -> list[str]:
        """The ceiling a new tenant should start with. Derived on the main API because only it is wired to the
        model gateway — the sysadmin plane has no LiteLLM configuration and deriving here would add one."""
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=_TIMEOUT) as client:
                response = await client.get(
                    f"/api/v1/{tenant_id}/access/default-tenant-rules",
                    headers=PlatformAccessProxy._forward_headers(request),
                )
                response.raise_for_status()
                return [str(rule) for rule in response.json()]
        except httpx.HTTPError as error:
            raise PlatformAccessProxy._gateway_error(error) from error

    @staticmethod
    async def fetch_tenant_access_matrix(
        base_url: str, tenant_id: str, request: Request, tenant_ids: list[str] | None
    ) -> AccessMatrixResponse:
        """Built on the main API because only it serves every controller and reaches the model gateway. The tenant
        limit is the main API's too: a selection over it comes back as its 422."""
        try:
            async with httpx.AsyncClient(base_url=base_url, timeout=_MATRIX_TIMEOUT) as client:
                response = await client.get(
                    f"/api/v1/{tenant_id}/access/tenant-matrix",
                    params=[("tenant_ids", selected_id) for selected_id in tenant_ids or []],
                    headers=PlatformAccessProxy._forward_headers(request),
                )
                response.raise_for_status()
                return AccessMatrixResponse.model_validate(response.json())
        except httpx.HTTPError as error:
            raise PlatformAccessProxy._gateway_error(error) from error

    @staticmethod
    def base_url_or_raise(base_url: str | None) -> str:
        """Shared by every controller that proxies to the platform API, so the "not configured" failure reads
        the same wherever it surfaces. Takes the value rather than the runner, so this stays independent of
        which object happens to expose it."""
        if base_url is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Sysadmin plane has no platform API base URL configured to proxy to.",
            )
        return base_url

    @staticmethod
    def _gateway_error(error: httpx.HTTPError) -> HTTPException:
        """Translate a failed upstream call into a gateway-appropriate status instead of a generic 500:
        an upstream HTTP error passes its status through (so a forwarded 401/403 stays a 401/403), while
        a network or timeout failure becomes 502 — both far more debuggable for the sysadmin caller."""
        if isinstance(error, httpx.HTTPStatusError):
            return HTTPException(status_code=error.response.status_code, detail=error.response.text)
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Could not reach the platform API: {error}",
        )

    @staticmethod
    def _forward_headers(request: Request) -> dict[str, str]:
        return {name: value for name in _FORWARDED_HEADERS if (value := request.headers.get(name))}
