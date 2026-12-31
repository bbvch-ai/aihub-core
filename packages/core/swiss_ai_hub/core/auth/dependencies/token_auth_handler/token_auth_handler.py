import asyncio
import logging
from datetime import UTC, datetime

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.bearer_auth_handler import BearerAuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.persistence.access.entities.bearer_token import BearerToken

logger = logging.getLogger(__name__)


class TokenAuthHandler(BearerAuthHandler):
    """
    A FastAPI dependency for token-based authentication.

    Validates bearer tokens from the database and returns user identity using
    Keycloak for profile data. Only the static superuser token, which internal
    services call the API with, derives ``is_sys_admin`` from its owner's realm
    roles. A token a user issued for a script never carries the sysadmin bypass,
    so a leaked one cannot reach the sysadmin plane even when its owner could.
    A user-issued token is also held to its scope; the static token has none.
    """

    async def __call__(
        self, request: Request, bearer_token: HTTPAuthorizationCredentials = Security(HTTPBearer())
    ) -> UserIdentity:
        token_str = bearer_token.credentials
        return await self.authenticate_token(token_str, request)

    async def authenticate_token(self, token_str: str, request: Request | None = None) -> UserIdentity:
        """
        Authenticates a user using a bearer token string.

        Resolves tenant context from the optional request parameter, falling back to
        the user's active tenant when the request carries none. Only a token that
        authenticated someone counts as used.
        """
        access_token = self.verify_token(token_str)
        keycloak_user, is_sys_admin = await asyncio.gather(
            KeycloakAdminService.get_user_by_id(access_token.user_oid),
            self._carries_sys_admin(access_token),
        )
        identity = await self.build_identity(
            user_id=access_token.user_oid,
            name=keycloak_user.name,
            email=keycloak_user.email,
            request=request,
            is_sys_admin=is_sys_admin,
            token_scope=self._scope_of(access_token),
        )
        access_token.record_use(datetime.now(UTC))
        return identity

    @staticmethod
    async def _carries_sys_admin(access_token: BearerToken) -> bool:
        """User-issued tokens are held to their owner's tenant roles, so Keycloak is only asked for the static one."""
        if not access_token.is_static:
            return False
        return SYS_ADMIN_ROLE in await KeycloakAdminService.get_user_realm_roles(access_token.user_oid)

    @staticmethod
    def _scope_of(access_token: BearerToken) -> list[str] | None:
        """The static token keeps the reach internal services rely on, so only a user-issued token is limited. A
        full-access scope limits nothing, so it becomes no scope: the runs such a token starts then carry none and
        behave exactly like a login's."""
        if access_token.is_static or AccessChecker.scope_grants_full_access(access_token.scope):
            return None
        return list(access_token.scope)

    @staticmethod
    def verify_token(token_str: str) -> BearerToken:
        if not token_str:
            raise HTTPException(status_code=401, detail="Token missing.")
        try:
            return BearerToken.verify_token(token_str)
        except ValueError as e:
            logger.warning(f"Token authentication failed: {e}")
            raise HTTPException(status_code=401, detail=str(e))
