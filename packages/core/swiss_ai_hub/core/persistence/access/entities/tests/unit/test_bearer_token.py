from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId

from swiss_ai_hub.core.persistence.access.entities.bearer_token import (
    LAST_USE_RESOLUTION,
    TOKEN_PREFIX,
    BearerToken,
)

pytestmark = pytest.mark.beanie

STATIC_TOKEN_NAME = "superuser-static-token"


@pytest.fixture
def user_oid() -> str:
    return str(ObjectId())


@pytest.fixture
def other_user_oid() -> str:
    return str(ObjectId())


def _in_a_day() -> datetime:
    return datetime.now(UTC) + timedelta(days=1)


def _random_token_value() -> str:
    return f"{TOKEN_PREFIX}{ObjectId()}"


async def _upsert_static_token(user_oid: str) -> BearerToken:
    return await BearerToken.upsert_static_token(
        name=STATIC_TOKEN_NAME, token_value=_random_token_value(), expiry_date=_in_a_day(), user_oid=user_oid
    )


async def _insert_row_from_before_the_static_flag(name: str, user_oid: str) -> ObjectId:
    """Rows written by earlier releases carry neither ``is_static`` nor ``last_used_at``."""
    row = {"name": name, "user_oid": user_oid, "token": _random_token_value(), "expiry_date": _in_a_day()}
    return (await BearerToken.get_pymongo_collection().insert_one(row)).inserted_id


async def _stored_last_use(token: BearerToken) -> datetime:
    return BearerToken._as_utc((await BearerToken.get(token.id)).last_used_at)


async def test_first_use_is_recorded(user_oid: str) -> None:
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)
    used_at = datetime.now(UTC)

    await token.record_use(used_at)

    assert abs(await _stored_last_use(token) - used_at) < timedelta(milliseconds=1)


async def test_recording_a_use_rewrites_no_other_field(user_oid: str) -> None:
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)
    await BearerToken.get_pymongo_collection().update_one({"_id": token.id}, {"$set": {"legacy": "kept"}})

    await token.record_use(datetime.now(UTC))

    stored = await BearerToken.get_pymongo_collection().find_one({"_id": token.id})
    assert stored["legacy"] == "kept"


async def test_use_within_resolution_is_not_written_again(user_oid: str) -> None:
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)
    first_use = datetime.now(UTC)
    await token.record_use(first_use)

    await (await BearerToken.get(token.id)).record_use(first_use + LAST_USE_RESOLUTION - timedelta(seconds=1))

    assert abs(await _stored_last_use(token) - first_use) < timedelta(milliseconds=1)


async def test_use_after_resolution_is_written(user_oid: str) -> None:
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)
    first_use = datetime.now(UTC)
    await token.record_use(first_use)
    later_use = first_use + LAST_USE_RESOLUTION + timedelta(seconds=1)

    await (await BearerToken.get(token.id)).record_use(later_use)

    assert abs(await _stored_last_use(token) - later_use) < timedelta(milliseconds=1)


async def test_issued_to_lists_own_tokens_newest_first_without_static_ones(user_oid: str, other_user_oid: str) -> None:
    older = await BearerToken.create_new_token("older", _in_a_day(), user_oid)
    newer = await BearerToken.create_new_token("newer", _in_a_day(), user_oid)
    await BearerToken.create_new_token("someone else's", _in_a_day(), other_user_oid)
    await _upsert_static_token(user_oid)

    assert [token.id for token in await BearerToken.issued_to(user_oid)] == [newer.id, older.id]


async def test_issued_to_lists_tokens_created_before_the_static_flag(user_oid: str) -> None:
    legacy_id = await _insert_row_from_before_the_static_flag("script", user_oid)

    tokens = await BearerToken.issued_to(user_oid)

    assert [token.id for token in tokens] == [legacy_id]
    assert tokens[0].last_used_at is None


async def test_upsert_marks_a_static_row_seeded_before_the_flag(user_oid: str) -> None:
    await _insert_row_from_before_the_static_flag(STATIC_TOKEN_NAME, user_oid)

    await _upsert_static_token(user_oid)

    assert await BearerToken.find({"user_oid": user_oid}).count() == 1
    assert await BearerToken.issued_to(user_oid) == []


async def test_static_token_survives_a_revoke_by_its_owner(user_oid: str) -> None:
    static = await _upsert_static_token(user_oid)

    assert await BearerToken.revoke_issued(str(static.id), user_oid) is False
    assert await BearerToken.get(static.id) is not None


async def test_revoke_issued_deletes_only_the_owners_token(user_oid: str, other_user_oid: str) -> None:
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)

    assert await BearerToken.revoke_issued(str(token.id), other_user_oid) is False
    assert await BearerToken.revoke_issued(str(token.id), user_oid) is True
    assert await BearerToken.get(token.id) is None


async def test_revoke_issued_rejects_a_malformed_id(user_oid: str) -> None:
    assert await BearerToken.revoke_issued("not-an-object-id", user_oid) is False


async def test_created_at_comes_from_the_document_id(user_oid: str) -> None:
    before = datetime.now(UTC).replace(microsecond=0)
    token = await BearerToken.create_new_token("script", _in_a_day(), user_oid)

    assert before <= token.created_at <= datetime.now(UTC)
