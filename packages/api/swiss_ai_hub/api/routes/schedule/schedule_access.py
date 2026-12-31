from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.persistence import ScheduleEntity, ScheduleKind
from swiss_ai_hub.core.scheduling import ScheduleOwnerResolver


class ScheduleAccess:
    """Which schedules one caller may see and change.

    System schedules need the schedule admin rule and admin access to their target profile (#2655). A personal one
    (#2656) is its owner's: the owner sees and changes it, and a schedule admin sees, pauses and deletes it but never
    changes or resumes it, because its runs act in the owner's name.
    """

    def __init__(self, user: UserIdentity) -> None:
        self.user = user
        self._access_checker = AccessChecker.from_user(user)

    @property
    def is_schedule_admin(self) -> bool:
        return self._access_checker.has_access(AccessChecker.service_admin_rule(ScheduleOwnerResolver.SERVICE_NAME))

    def administers_target(self, agent_class: str, agent_id: str) -> bool:
        return self._access_checker.has_access(AccessChecker.agent_instance_admin_rule(agent_class, agent_id))

    def is_owner(self, schedule: ScheduleEntity) -> bool:
        return schedule.owner is not None and schedule.owner.user_id == self.user.id

    def can_view(self, schedule: ScheduleEntity) -> bool:
        """Also what allows pausing and deleting."""
        match schedule.kind:
            case ScheduleKind.PERSONAL:
                return self.is_owner(schedule) or self.is_schedule_admin
            case ScheduleKind.SYSTEM:
                return self.is_schedule_admin and self.administers_target(schedule.agent_class, schedule.agent_id)

    def can_edit(self, schedule: ScheduleEntity) -> bool:
        """What allows changing and resuming: anything that decides what a run does, or that it runs again."""
        match schedule.kind:
            case ScheduleKind.PERSONAL:
                return self.is_owner(schedule)
            case ScheduleKind.SYSTEM:
                return self.can_view(schedule)

    def as_run_owner(self) -> UserIdentity:
        """The caller as their personal runs will act: without the sysadmin bypass, which a run never gets.

        Checking a personal schedule against this identity on save is what keeps a sysadmin from saving one that
        would be blocked at its first run.
        """
        return self.user.model_copy(update={"is_sys_admin": False, "openwebui_sys_admin": False})
