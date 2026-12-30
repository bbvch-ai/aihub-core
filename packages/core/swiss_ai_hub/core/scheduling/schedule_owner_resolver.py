import asyncio
import logging

from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.tenant_identity import TenantIdentity
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.infrastructure.opentelemetry.tracing.decorators.trace_fn import trace_fn
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.persistence.scheduling.schedule_block_reason import ScheduleBlockReason
from swiss_ai_hub.core.persistence.scheduling.schedule_entity import ScheduleEntity

logger = logging.getLogger(__name__)

_OwnerKey = tuple[str, str]


class ScheduleOwnerResolver:
    """Rebuilds a personal schedule's owner as they are now, or says why their schedule may not run.

    A scheduled run has no request to take the identity from, so it is read from Keycloak and the tenant's roles when
    an occurrence falls due. Reading it then rather than storing it at save time is what makes access the owner loses
    stop their schedule.

    One instance per scheduler tick: it looks each owner up once per tick, however many of their schedules fall due in
    it, so a morning when every user's schedule fires at 08:00 costs one lookup per user rather than one per schedule.
    Nothing is kept across ticks, so what an owner may do is never older than the tick.
    """

    SERVICE_NAME = "schedule"

    def __init__(self) -> None:
        # Tasks rather than results, so a Keycloak failure is raised to every schedule of that owner in the tick
        # instead of being retried, with its timeout, once per schedule.
        self._owners: dict[_OwnerKey, asyncio.Task[UserIdentity | ScheduleBlockReason]] = {}

    @staticmethod
    def personal_schedule_rule() -> str:
        """The rule that lets a user create and run personal schedules; admins grant it per role."""
        return AccessChecker.service_user_rule(ScheduleOwnerResolver.SERVICE_NAME)

    async def resolve(self, schedule: ScheduleEntity) -> UserIdentity | ScheduleBlockReason:
        if schedule.owner is None:
            raise ValueError(f"Schedule {schedule.id} has no owner; only personal schedules run in a user's name")
        owner = await self._owner(schedule.owner.user_id, schedule.tenant_id)
        if isinstance(owner, ScheduleBlockReason):
            return owner
        # The name the schedule was saved with, which is what its earlier runs showed, and the scope of the token that
        # set its message: Keycloak knows nothing of a token, so the rebuilt owner would otherwise run with full access.
        # Per schedule, since one owner's schedules may each have been saved under a different scope.
        owner = owner.model_copy(update={"name": schedule.owner.display_name, "token_scope": schedule.token_scope})
        # Reads the roles' rules from MongoEngine, so off the event loop the API's requests share.
        reason = await asyncio.to_thread(
            ScheduleOwnerResolver.block_reason, owner, schedule.agent_class, schedule.agent_id
        )
        return reason or owner

    def _owner(self, user_id: str, tenant_id: str) -> asyncio.Task[UserIdentity | ScheduleBlockReason]:
        key = (user_id, tenant_id)
        if key not in self._owners:
            self._owners[key] = asyncio.create_task(ScheduleOwnerResolver.rebuild_owner(user_id, tenant_id))
        return self._owners[key]

    @staticmethod
    @trace_fn
    async def rebuild_owner(user_id: str, tenant_id: str) -> UserIdentity | ScheduleBlockReason:
        """The owner as a member of the tenant, or why they no longer are one; the target agent is not checked here."""
        # A deleted user is told apart by the 404 itself, since every later Keycloak call would answer one too and
        # count the run as failed to start instead of saying why it may not.
        keycloak_user = await KeycloakAdminService.find_user_by_id(user_id)
        if keycloak_user is None:
            return ScheduleBlockReason.OWNER_DELETED
        if not await KeycloakAdminService.is_user_member_of_tenant(user_id, tenant_id):
            return ScheduleBlockReason.OWNER_LEFT_TENANT
        if not keycloak_user.enabled:
            return ScheduleBlockReason.OWNER_DISABLED
        tenant = await asyncio.to_thread(TenantMetadataEntity.get_metadata_by_tenant_id, tenant_id)
        if tenant is None:
            return ScheduleBlockReason.OWNER_LEFT_TENANT
        roles = await asyncio.to_thread(UserTenantRoleEntity.get_roles_for_user_in_tenant, user_id, tenant_id)
        return UserIdentity(
            id=user_id,
            name=keycloak_user.username,
            email=keycloak_user.email,
            roles=roles,
            acting_within_tenant=TenantIdentity.from_tenant_metadata_entity(tenant),
            # Never the sysadmin bypass: a timer acting for a person must not hold more than the tenant grants them.
            is_sys_admin=False,
        )

    @staticmethod
    def block_reason(owner: UserIdentity, agent_class: str, agent_id: str) -> ScheduleBlockReason | None:
        """What the owner lacks to run this schedule, checked the same way on save and at every due occurrence."""
        access_checker = AccessChecker.from_user(owner)
        if not access_checker.has_access(ScheduleOwnerResolver.personal_schedule_rule()):
            return ScheduleBlockReason.OWNER_LOST_SCHEDULE_ACCESS
        if not access_checker.has_access_to_agent(agent_class, agent_id):
            return ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS
        return None
