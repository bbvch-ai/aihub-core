from datetime import datetime

from fastapi import HTTPException, status
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import BearerToken

from swiss_ai_hub.api.routes.token.dto.create_token_response import CreateTokenResponse
from swiss_ai_hub.api.routes.token.dto.token_response import TokenResponse


class TokenService:
    MINTING_REFUSED_DETAIL = "Only a login or a full-access API token can create API tokens."

    @staticmethod
    def create_token(name: str, expiry_date: datetime, scope: list[str], user: UserIdentity) -> CreateTokenResponse:
        """The token string is in this response and in no other, so the caller must keep it now. Not traced:
        ``trace_fn`` records return values, and this one is a secret.

        A scoped token may not mint: its new token would be held only to the owner's roles, so a leaked narrow token
        could otherwise widen itself. Model rules are normalized as role rules are, so they match the checker."""
        if not AccessChecker.scope_grants_full_access(user.token_scope):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=TokenService.MINTING_REFUSED_DETAIL)
        normalized_scope = list(dict.fromkeys(AccessChecker.normalize_model_access_rule(rule) for rule in scope))
        return CreateTokenResponse.from_entity(
            BearerToken.create_new_token(name, expiry_date, user.id, normalized_scope)
        )

    @staticmethod
    @trace_fn
    def list_tokens(user: UserIdentity) -> list[TokenResponse]:
        """Tokens belong to the user rather than a tenant, so every tenant lists the same ones."""
        return [TokenResponse.from_entity(token) for token in BearerToken.issued_to(user.id)]

    @staticmethod
    @trace_fn
    def revoke_token(token_id: str, user: UserIdentity) -> None:
        """Another user's token answers 404 like a missing one, so ids cannot be probed."""
        if not BearerToken.revoke_issued(token_id, user.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found.")
