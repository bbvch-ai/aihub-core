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


class ScheduleOwnerResolver:
    """Rebuilds a personal schedule's owner as they are now, or says why their schedule may not run.

    A scheduled run has no request to take the identity from, so it is read from Keycloak and the tenant's roles at
    every due occurrence. Reading it then rather than storing it at save time is what makes access the owner loses
    stop their schedule.
    """

    SERVICE_NAME = "schedule"

    @staticmethod
    def personal_schedule_rule() -> str:
        """The rule that lets a user create and run personal schedules; admins grant it per role."""
        return AccessChecker.service_user_rule(ScheduleOwnerResolver.SERVICE_NAME)

    @staticmethod
    @trace_fn
    async def resolve(schedule: ScheduleEntity) -> UserIdentity | ScheduleBlockReason:
        if schedule.owner is None:
            raise ValueError(f"Schedule {schedule.id} has no owner; only personal schedules run in a user's name")
        user_id = schedule.owner.user_id
        # Checked first because every later Keycloak call answers a deleted user with a 404, which would count the
        # run as failed to start instead of saying why it may not.
        if not await KeycloakAdminService.user_exists(user_id):
            return ScheduleBlockReason.OWNER_DELETED
        if not await KeycloakAdminService.is_user_member_of_tenant(user_id, schedule.tenant_id):
            return ScheduleBlockReason.OWNER_LEFT_TENANT
        keycloak_user = await KeycloakAdminService.get_user_by_id(user_id)
        if not keycloak_user.enabled:
            return ScheduleBlockReason.OWNER_DISABLED
        tenant = await asyncio.to_thread(TenantMetadataEntity.get_metadata_by_tenant_id, schedule.tenant_id)
        if tenant is None:
            return ScheduleBlockReason.OWNER_LEFT_TENANT
        roles = await asyncio.to_thread(UserTenantRoleEntity.get_roles_for_user_in_tenant, user_id, schedule.tenant_id)
        owner = UserIdentity(
            id=user_id,
            name=schedule.owner.display_name,
            email=keycloak_user.email,
            roles=roles,
            acting_within_tenant=TenantIdentity.from_tenant_metadata_entity(tenant),
            # Never the sysadmin bypass: a timer acting for a person must not hold more than the tenant grants them.
            is_sys_admin=False,
        )
        # Reads the roles' rules from MongoEngine, so off the event loop the API's requests share.
        reason = await asyncio.to_thread(
            ScheduleOwnerResolver.block_reason, owner, schedule.agent_class, schedule.agent_id
        )
        return reason or owner

    @staticmethod
    def block_reason(owner: UserIdentity, agent_class: str, agent_id: str) -> ScheduleBlockReason | None:
        """What the owner lacks to run this schedule, checked the same way on save and at every due occurrence."""
        access_checker = AccessChecker.from_user(owner)
        if not access_checker.has_access(ScheduleOwnerResolver.personal_schedule_rule()):
            return ScheduleBlockReason.OWNER_LOST_SCHEDULE_ACCESS
        if not access_checker.has_access_to_agent(agent_class, agent_id):
            return ScheduleBlockReason.OWNER_LOST_AGENT_ACCESS
        return None
