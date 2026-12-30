import hashlib
import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Self

from beanie import Document, Insert, PydanticObjectId, Replace, Save, SaveChanges, before_event
from pydantic import Field, ValidationError, field_validator
from pymongo import ASCENDING, IndexModel

from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.scheduling.schedule_actor import ScheduleActor
from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_kind import ScheduleKind
from swiss_ai_hub.core.persistence.scheduling.schedule_run_outcome import ScheduleRunOutcome
from swiss_ai_hub.core.scheduling.cron_schedule import CronSchedule

logger = logging.getLogger(__name__)

_MIGRATED_SCHEDULE_ID_DOMAIN = "swiss-ai-hub:migrated-profile-schedule"


class ScheduleEntity(Document):
    """One cron schedule aimed at one agent profile, stored in the `schedules` collection.

    A profile can carry any number of these, each with its own tenant, owner, pause state and run thread, which is
    what the single `cron` field on the profile could not express (#2655). A personal one (#2656) also names its
    owner and the message it sends.
    """

    kind: Annotated[ScheduleKind, Field(description="Who the schedule belongs to.")] = ScheduleKind.SYSTEM
    name: Annotated[str, Field(description="Shown on the Schedules page.")]
    agent_class: Annotated[str, Field(description="Class of the profile the schedule starts.")]
    agent_id: Annotated[str, Field(description="Id of the profile the schedule starts.")]
    cron: Annotated[
        dict[str, Any],
        Field(
            description="The `CronSchedule` fields, stored raw: rows migrated from a profile may not validate, and "
            "they must still load so the page can show them as invalid."
        ),
    ]
    tenant_id: Annotated[str, Field(description="The tenant the schedule was created in.")]
    created_by: Annotated[
        ScheduleActor | None, Field(description="Who created it; None for a schedule migrated from a profile.")
    ] = None
    updated_by: Annotated[ScheduleActor | None, Field(description="Who changed it last.")] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    active: Annotated[bool, Field(description="False while the schedule is paused.")] = True
    effective_since: Annotated[
        datetime,
        Field(
            description="The scheduler never fires an occurrence at or before this instant. Moved forward on "
            "create, resume and every cron change, so runs missed while paused are not fired on resume."
        ),
    ]
    thread_id: Annotated[
        PydanticObjectId,
        Field(
            description="The thread every run of this schedule fires into. Set by the server only and never "
            "returned by the API: retention prunes exactly these threads, so a client-chosen id would let a "
            "client have another thread's history deleted."
        ),
    ]
    last_run_at: Annotated[datetime | None, Field(description="The occurrence the scheduler last fired.")] = None
    last_run_outcome: Annotated[
        ScheduleRunOutcome | None, Field(description="Whether that occurrence's run was started.")
    ] = None
    blocked_reason: Annotated[
        ScheduleBlockReason | None,
        Field(description="Why the last due occurrence was not started; set only with a `blocked` outcome."),
    ] = None
    owner: Annotated[
        ScheduleActor | None,
        Field(description="Whose name a personal schedule's runs act in; None for a system schedule."),
    ] = None
    message: Annotated[
        str | None, Field(description="What a personal schedule sends to its chat agent; None for a system schedule.")
    ] = None
    locale: Annotated[
        str | None, Field(description="The owner's language when saving, which a personal run answers in.")
    ] = None
    token_scope: Annotated[
        list[str] | None,
        Field(
            description="The scope of the API token that last set a personal schedule's message, which its runs stay "
            "within; None when a login or a full-access token set it, and for a system schedule."
        ),
    ] = None

    class Settings:
        name = "schedules"
        keep_nulls = False
        use_state_management = True
        state_management_replace_objects = True
        indexes = [
            IndexModel([("agent_class", ASCENDING), ("agent_id", ASCENDING)]),
            IndexModel([("tenant_id", ASCENDING)]),
            IndexModel([("active", ASCENDING)]),
            IndexModel([("tenant_id", ASCENDING), ("owner.user_id", ASCENDING)]),
            IndexModel([("thread_id", ASCENDING)], unique=True),
        ]

    @field_validator("created_at", "updated_at", "effective_since", "last_run_at", mode="after")
    @classmethod
    def _as_utc(cls, value: datetime | None) -> datetime | None:
        """Mongo hands datetimes back naive; they are UTC, and the scheduler compares them with aware ones."""
        if value is None or value.tzinfo is not None:
            return value
        return value.replace(tzinfo=UTC)

    @before_event(Insert, Replace, Save, SaveChanges)
    def _touch_updated_at(self) -> None:
        self.updated_at = datetime.now(UTC)

    def parsed_cron(self) -> CronSchedule | None:
        """The schedule, or None when the stored value does not validate.

        Not fail-fast on purpose: only rows migrated from a profile can hold an invalid value, and one of them must
        neither stop the scheduler's tick nor hide every other schedule from the page.
        """
        try:
            return CronSchedule.model_validate(self.cron)
        except ValidationError:
            return None

    @staticmethod
    def migrated_schedule_id(agent_class: str, agent_id: str) -> PydanticObjectId:
        """The id a profile's migrated schedule gets, the same on every replica so concurrent starts converge.

        Unkeyed on purpose: the schedule id is returned by the API anyway. Only the thread id must be unguessable.
        """
        digest = hashlib.sha256(f"{_MIGRATED_SCHEDULE_ID_DOMAIN}/{agent_class}/{agent_id}".encode()).digest()
        return PydanticObjectId(digest[:12])

    @classmethod
    @trace_fn
    async def insert_if_absent(cls, schedule: Self) -> bool:
        """Inserts `schedule` unless a document with its id exists; returns whether it inserted.

        Every field goes under `$setOnInsert` and none under `$set`, so when replicas race the first write wins and
        the others change nothing. Beanie's `upsert(on_insert=...)` reads before it inserts, which is not atomic.
        Under such a race FerretDB may report every racer as the inserter, so the result is fit for logging only.
        """
        fields = schedule.model_dump(by_alias=True, exclude={"id", "revision_id"}, exclude_none=True)
        result = await cls.get_pymongo_collection().update_one(
            {"_id": schedule.id}, {"$setOnInsert": fields}, upsert=True
        )
        return result.upserted_id is not None

    @classmethod
    @trace_fn
    async def find_active(cls) -> list[Self]:
        return await cls.find({"active": True}).to_list()

    @classmethod
    @trace_fn
    async def all_thread_ids(cls) -> list[str]:
        """The thread of every schedule, paused or skipped ones included; only the field, not the documents.

        What retention prunes. Safe for every schedule because only the server ever sets `thread_id`.
        """
        cursor = cls.get_pymongo_collection().find({}, {"thread_id": 1})
        return [str(row["thread_id"]) async for row in cursor if row.get("thread_id")]

    @classmethod
    @trace_fn
    async def find_for_tenant(cls, tenant_id: str) -> list[Self]:
        return await cls.find({"tenant_id": tenant_id}).sort("name").to_list()

    @classmethod
    @trace_fn
    async def find_in_tenant(cls, tenant_id: str, schedule_id: PydanticObjectId) -> Self | None:
        return await cls.find_one({"_id": schedule_id, "tenant_id": tenant_id})

    @classmethod
    @trace_fn
    async def find_for_profile(cls, agent_class: str, agent_id: str) -> list[Self]:
        return await cls.find({"agent_class": agent_class, "agent_id": agent_id}).to_list()

    @classmethod
    @trace_fn
    async def delete_for_profile(cls, agent_class: str, agent_id: str) -> int:
        """Deletes the profile's schedules in every tenant, since profiles themselves belong to none."""
        result = await cls.find({"agent_class": agent_class, "agent_id": agent_id}).delete()
        return result.deleted_count if result else 0

    @classmethod
    @trace_fn
    async def delete_for_tenant(cls, tenant_id: str) -> int:
        result = await cls.find({"tenant_id": tenant_id}).delete()
        return result.deleted_count if result else 0

    @classmethod
    @trace_fn
    async def find_for_owner(cls, tenant_id: str, user_id: str) -> list[Self]:
        return await cls.find({"tenant_id": tenant_id, "owner.user_id": user_id}).sort("name").to_list()

    @classmethod
    @trace_fn
    async def record_run(
        cls,
        schedule_id: PydanticObjectId,
        occurrence: datetime,
        outcome: ScheduleRunOutcome,
        blocked_reason: ScheduleBlockReason | None = None,
    ) -> None:
        """One update, so the scheduler never overwrites a concurrent edit of the same document.

        The reason is cleared by any outcome but `blocked`, so the page stops saying why once the owner may run it.
        """
        update: dict[str, Any] = {"$set": {"last_run_at": occurrence, "last_run_outcome": outcome.value}}
        if blocked_reason is None:
            update["$unset"] = {"blocked_reason": ""}
        else:
            update["$set"]["blocked_reason"] = blocked_reason.value
        await cls.find({"_id": schedule_id}).update(update)
