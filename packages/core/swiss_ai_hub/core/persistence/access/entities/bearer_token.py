import secrets
from datetime import UTC, datetime, timedelta
from typing import Self

from beanie import Document
from bson import ObjectId
from pydantic import ConfigDict, Field
from pymongo import ASCENDING, DESCENDING, IndexModel

from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn

TOKEN_PREFIX = "sk-"
LAST_USE_RESOLUTION = timedelta(minutes=5)


class BearerToken(Document):
    """A bearer API token. All tokens — user-issued and the static superuser token —
    share a single format: ``sk-<url-safe-random>``. Lookup is a direct, indexed
    match on the ``token`` field; no embedded ObjectId or parsing magic.

    Unknown fields are kept (`extra="allow"`): the MongoEngine document ran `strict: False`, and a token row losing
    a field on rewrite would be silent data loss on the authentication path.
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    version: int = Field(default=1, alias="_version")
    user_oid: str
    name: str
    token: str
    expiry_date: datetime
    last_used_at: datetime | None = None
    is_static: bool = False

    class Settings:
        name = "tokens"
        keep_nulls = False
        use_state_management = True
        state_management_replace_objects = True
        indexes = [IndexModel([("token", ASCENDING)], unique=True)]

    @property
    def created_at(self) -> datetime:
        return self.id.generation_time

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        """The client hands back naive datetimes that are UTC by convention."""
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    @classmethod
    @trace_fn
    async def verify_token(cls, token_str: str) -> Self:
        """Validates a bearer token by direct lookup and expiry check.

        Failure modes are distinct in the error message so operators can tell
        malformed inputs (wrong prefix — often a misconfigured client or a stale
        token from before the ``sk-`` migration) from unknown tokens (revoked
        or never existed) from expired tokens (rotation overdue).
        """
        if not token_str.startswith(TOKEN_PREFIX):
            raise ValueError(f"Malformed token: missing '{TOKEN_PREFIX}' prefix")

        token_obj = await cls.find_one({"token": token_str})
        if not token_obj:
            raise ValueError("Unknown token: no matching row (revoked or never issued)")

        if cls._as_utc(token_obj.expiry_date) < datetime.now(UTC):
            raise ValueError("Expired token: expiry is in the past")

        return token_obj

    @trace_fn
    async def record_use(self, used_at: datetime) -> None:
        """Writes at most once per ``LAST_USE_RESOLUTION``, so a script calling the API in a loop does not turn
        every request into a database write. A partial `$set`, so it never rewrites the rest of the row."""
        if self.last_used_at is not None and self._as_utc(self.last_used_at) > used_at - LAST_USE_RESOLUTION:
            return
        await self.set({"last_used_at": used_at})

    @classmethod
    @trace_fn
    async def issued_to(cls, user_oid: str) -> list[Self]:
        """The user's own tokens, newest first. Static tokens are left out: internal services authenticate with them,
        and revoking one would cut those services off until the next restart."""
        return await cls.find({"user_oid": user_oid, "is_static": {"$ne": True}}).sort([("_id", DESCENDING)]).to_list()

    @classmethod
    @trace_fn
    async def revoke_issued(cls, token_id: str, user_oid: str) -> bool:
        """False when the user holds no such token, so a caller cannot tell another user's token from none."""
        if not ObjectId.is_valid(token_id):
            return False
        result = await cls.find({"_id": ObjectId(token_id), "user_oid": user_oid, "is_static": {"$ne": True}}).delete()
        return result is not None and result.deleted_count > 0

    @classmethod
    @trace_fn
    async def create_new_token(cls, name: str, expiry_date: datetime, user_oid: str) -> Self:
        """Creates a new API token with a freshly generated ``sk-<random>`` value."""
        token_value = f"{TOKEN_PREFIX}{secrets.token_urlsafe(48)}"
        return await cls(name=name, expiry_date=expiry_date, user_oid=user_oid, token=token_value).insert()

    @classmethod
    @trace_fn
    async def upsert_static_token(cls, name: str, token_value: str, expiry_date: datetime, user_oid: str) -> Self:
        """Upserts a fixed-value bearer token (used to materialize the superuser token from env).

        Keyed by ``name`` + ``user_oid`` so repeated startup invocations reuse the same row. Marked static so its owner
        can neither see nor revoke it through the token endpoints.
        """
        if not token_value.startswith(TOKEN_PREFIX):
            raise ValueError(f"Static token must start with '{TOKEN_PREFIX}'")

        token_obj = await cls.find_one({"name": name, "user_oid": user_oid})
        if token_obj:
            token_obj.token = token_value
            token_obj.expiry_date = expiry_date
            token_obj.is_static = True
            await token_obj.save_changes()
            return token_obj
        return await cls(
            name=name, user_oid=user_oid, token=token_value, expiry_date=expiry_date, is_static=True
        ).insert()
