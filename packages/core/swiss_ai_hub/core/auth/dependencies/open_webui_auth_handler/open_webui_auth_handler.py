import hashlib
import hmac
import logging
import re
import time
from typing import ClassVar

from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.dependencies.auth_settings import AuthSettings
from swiss_ai_hub.core.auth.dependencies.token_auth_handler.token_auth_handler import TokenAuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.keycloak.models.keycloak_user import KeycloakUser
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE

logger = logging.getLogger(__name__)


class OpenWebuiAuthHandler(AuthHandler):
    """
    A FastAPI dependency for OpenWebUI authentication.

    Validates the HMAC signature from OpenWebUI headers and resolves the user identity from Keycloak. The signature
    covers the time it was made, so a captured header set stops working once it is older than
    ``SIGNATURE_MAX_AGE_SECONDS``. A signed request is decided here alone, see ``TokenAndOauth2Handler``.
    """

    SIGNATURE_MAX_AGE_SECONDS: ClassVar[int] = 300
    SIGNATURE_HEADER: ClassVar[str] = "X-OpenWebUI-Signature"
    _TIMESTAMP_PATTERN: ClassVar[re.Pattern[str]] = re.compile(r"\d{1,12}", re.ASCII)

    @classmethod
    def is_signed(cls, request: Request) -> bool:
        """Only the pipe functions sign. OpenWebUI's own connections forward the user in unsigned headers."""
        return cls.SIGNATURE_HEADER in request.headers

    def __init__(self, base_auth_handler: TokenAuthHandler):
        """Initialize with a token auth handler to verify the bearer token."""
        self.base_auth_handler = base_auth_handler

        secret = AuthSettings().OPEN_WEBUI_SIGNING_SECRET.get_secret_value()
        self.signing_secret = secret.encode("utf-8")

    def _verify_signature(self, signature_to_check: str, timestamp: str, user_name: str, user_email: str) -> bool:
        """Verifies the HMAC-SHA256 signature from OpenWebUI headers."""
        message = f"ts:{timestamp},name:{user_name},email:{user_email}".encode()
        expected_signature = hmac.new(self.signing_secret, message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected_signature, signature_to_check)

    def _reject_unless_recently_signed(self, request: Request, signature: str, user_name: str, user_email: str) -> None:
        """The signature is checked before the age, so a logged age is one OpenWebUI really sent. A timestamp ahead of
        the API's clock is refused too, or a clock running fast in OpenWebUI would keep a captured set valid longer."""
        timestamp = request.headers.get("X-OpenWebUI-Timestamp")
        if timestamp is None or not self._TIMESTAMP_PATTERN.fullmatch(timestamp):
            logger.warning("OpenWebUI request without a valid signature timestamp. Is the pipe function up to date?")
            raise HTTPException(status_code=401, detail="Missing or malformed X-OpenWebUI-Timestamp.")

        if not self._verify_signature(signature, timestamp, user_name, user_email):
            logger.warning("Invalid OpenWebUI signature for user. The request may be tampered.")
            raise HTTPException(status_code=401, detail="Invalid OpenWebUI signature.")

        age_seconds = int(time.time()) - int(timestamp)
        if abs(age_seconds) > self.SIGNATURE_MAX_AGE_SECONDS:
            logger.warning(
                f"OpenWebUI signature is {age_seconds}s old, outside the {self.SIGNATURE_MAX_AGE_SECONDS}s window. "
                "The same age on every request points to clock skew between OpenWebUI and the API."
            )
            raise HTTPException(status_code=401, detail="Expired OpenWebUI signature.")

    @staticmethod
    async def _find_enabled_keycloak_user(user_email: str) -> KeycloakUser:
        """OpenWebUI keeps its own session after Keycloak deletes or disables the user, so the pipe goes on signing
        for them."""
        keycloak_user = await KeycloakAdminService.find_user_by_email(user_email)
        if not keycloak_user:
            logger.error(f"OpenWebUI user with email {user_email} not found in Keycloak")
            raise HTTPException(
                status_code=401,
                detail="User not found. Please login via OAuth2 before using OpenWebUI integration.",
            )
        if not keycloak_user.enabled:
            logger.warning(f"OpenWebUI user {keycloak_user.id} is disabled in Keycloak")
            raise HTTPException(status_code=403, detail="This account is disabled.")
        return keycloak_user

    async def __call__(
        self, request: Request, bearer_token: HTTPAuthorizationCredentials | None = Security(HTTPBearer())
    ) -> UserIdentity:
        await self.base_auth_handler.verify_token(bearer_token.credentials if bearer_token else "")

        user_name = request.headers.get("X-OpenWebUI-User-Name")
        user_email = request.headers.get("X-OpenWebUI-User-Email")
        signature = request.headers.get(self.SIGNATURE_HEADER)

        if not (user_name and user_email and signature):
            raise HTTPException(
                status_code=400,
                detail="Required OpenWebUI headers are missing "
                "(X-OpenWebUI-User-Name, X-OpenWebUI-User-Email, X-OpenWebUI-Signature).",
            )

        self._reject_unless_recently_signed(request, signature, user_name, user_email)

        logger.info("Successfully authenticated OpenWebUI user via signature")

        keycloak_user = await self._find_enabled_keycloak_user(user_email)

        # A sysadmin holding no tenant role would be refused every agent the chat offers them. The signed headers only
        # prove who the user is (this handler runs first on every route), so they get the chat's user access, never
        # is_sys_admin and with it the sysadmin plane.
        realm_roles = await KeycloakAdminService.get_user_realm_roles(keycloak_user.id)
        return await self.build_identity(
            user_id=keycloak_user.id,
            name=keycloak_user.name,
            email=keycloak_user.email,
            request=request,
            openwebui_sys_admin=SYS_ADMIN_ROLE in realm_roles,
        )

    async def authenticate_token(self, token: str) -> UserIdentity:
        """OpenWebuiAuthHandler requires request context and cannot be used for token-only authentication."""
        raise NotImplementedError("OpenWebuiAuthHandler does not support token authentication without request context")
