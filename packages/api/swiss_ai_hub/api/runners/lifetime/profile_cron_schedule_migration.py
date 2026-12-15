import logging
from datetime import UTC, datetime
from typing import Any

from beanie import PydanticObjectId
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence import (
    AgentConfigEntityDocument,
    AgentInstanceRef,
    RoleEntity,
    ScheduleEntity,
    ScheduleKind,
    TenantMetadataEntity,
    ThreadEntity,
)
from swiss_ai_hub.core.scheduling import CronSchedule, SchedulerSettings

logger = logging.getLogger(__name__)

PROFILE_CRON_KEY = "cron"


class ProfileCronScheduleMigration:
    """Turns the schedule stored in a profile's `cron` field into a system schedule of its own (#2655).

    Runs before the scheduler starts, on every replica at once, so it is safe to race: the schedule's id is derived from
    the profile and every field is written with `$setOnInsert`, and the key is removed only while the profile still
    holds what was read. A failed removal is retried on the next start, which finds the schedule already there.

    A profile has no `tenant_id`, but it records the tenant it was made in, and the schedule goes there so that tenant's
    admins keep seeing and stopping it: a tenant's default profile names it in `default_for_tenant_id`, and creating a
    profile gives the creator's tenant a role holding the profile's admin rule (#1482). Only a profile that resolves to
    no tenant, or to several, goes to the fallback tenant.
    """

    def __init__(self, fallback_tenant_id: str, settings: SchedulerSettings | None = None) -> None:
        self._fallback_tenant_id = fallback_tenant_id
        self._max_catchup = (settings or SchedulerSettings()).max_catchup

    async def run(self) -> list[str]:
        """Migrates every profile still carrying a schedule; returns the ones it created a schedule for."""
        # One instant for every profile. Set this far back, the floor never limits a tick's window, which never
        # starts before `now - max_catchup`, so runs due while the API restarted are still caught up.
        effective_since = datetime.now(UTC) - self._max_catchup
        created: list[str] = []
        profiles = await AgentConfigEntityDocument.find_with_config_key(PROFILE_CRON_KEY)
        tenants_by_admin_rule = self._tenants_holding_admin_rules(profiles)
        for profile in profiles:
            raw = profile.config_data[PROFILE_CRON_KEY]
            tenant_id = self._tenant_for(profile, tenants_by_admin_rule)
            if not CronSchedule.is_unscheduled(raw) and await self._create_schedule(
                profile, raw, tenant_id, effective_since
            ):
                created.append(f"{profile.agent_class}/{profile.agent_id}")
            await self._remove_key(profile)
        return created

    @staticmethod
    def _tenants_holding_admin_rules(profiles: list[AgentConfigEntityDocument]) -> dict[str, set[str]]:
        """For each profile's admin rule, the tenants with a role holding exactly that rule whose own ceiling grants
        it too; one query for the roles and one for the tenants.

        Matched by rule rather than by the `{AgentId}Admin` role name: that name PascalCases the agent id, so two ids
        can share it, and a tenant admin can give any role that name. The ceiling decides because a tenant admin can
        also put any rule into one of their roles: without it, a tenant could claim another tenant's profile, and its
        schedule, by holding the rule alone.
        """
        rules = {AccessChecker.agent_instance_admin_rule(p.agent_class, p.agent_id) for p in profiles}
        if not rules:
            return {}
        roles_by_admin_rule: dict[str, set[str]] = {}
        for role in RoleEntity.objects(access_rules__in=list(rules)):
            # Required on save, but a row written around MongoEngine may lack it, and one such row must not stop the
            # API from starting.
            if not role.tenant_id:
                continue
            for rule in rules.intersection(role.access_rules):
                roles_by_admin_rule.setdefault(rule, set()).add(role.tenant_id)
        candidates = set().union(*roles_by_admin_rule.values())
        ceilings = {tenant.id: tenant.access_rules for tenant in TenantMetadataEntity.objects(id__in=list(candidates))}
        return {
            rule: {
                tenant_id
                for tenant_id in tenant_ids
                if AccessChecker.rules_grant_admin(ceilings.get(tenant_id, []), rule)
            }
            for rule, tenant_ids in roles_by_admin_rule.items()
        }

    def _tenant_for(self, profile: AgentConfigEntityDocument, tenants_by_admin_rule: dict[str, set[str]]) -> str:
        if profile.default_for_tenant_id:
            return profile.default_for_tenant_id
        rule = AccessChecker.agent_instance_admin_rule(profile.agent_class, profile.agent_id)
        tenants = tenants_by_admin_rule.get(rule, set())
        if len(tenants) == 1:
            return next(iter(tenants))
        logger.warning(
            "Cannot tell which tenant %s/%s belongs to (tenants holding its admin rule: %s); its schedule goes to "
            "the fallback tenant %s",
            profile.agent_class,
            profile.agent_id,
            ", ".join(sorted(tenants)) or "none",
            self._fallback_tenant_id,
        )
        return self._fallback_tenant_id

    async def _create_schedule(
        self, profile: AgentConfigEntityDocument, raw: Any, tenant_id: str, effective_since: datetime
    ) -> bool:
        cron = raw if isinstance(raw, dict) else {"value": raw}
        schedule = ScheduleEntity(
            id=ScheduleEntity.migrated_schedule_id(profile.agent_class, profile.agent_id),
            kind=ScheduleKind.SYSTEM,
            name=profile.name.in_locale(LocaleHandler.DEFAULT_LOCALE) or profile.agent_id,
            agent_class=profile.agent_class,
            agent_id=profile.agent_id,
            cron=cron,
            tenant_id=tenant_id,
            effective_since=effective_since,
            # The profile's existing keyed thread, so the runs fired before the upgrade stay in one history.
            thread_id=PydanticObjectId(
                ThreadEntity.scheduled_thread_id(
                    AgentInstanceRef(agent_class=profile.agent_class, agent_id=profile.agent_id)
                )
            ),
        )
        if schedule.parsed_cron() is None:
            # Kept rather than dropped, so the admin sees the schedule they once configured and can fix it.
            logger.warning(
                "The schedule of %s/%s is not valid; migrating it as an invalid schedule that will not fire",
                profile.agent_class,
                profile.agent_id,
            )
        created = await ScheduleEntity.insert_if_absent(schedule)
        # The profile's runs fired into a thread named "Scheduled runs"; it now belongs to this schedule. Renamed
        # even when the schedule already existed, since a start that died after the insert left the old name, and
        # to the stored name, which an admin may have changed since.
        stored = await ScheduleEntity.get(schedule.id)
        if stored is not None:
            await ThreadEntity.rename_if_exists(stored.thread_id, stored.name)
        return created

    @staticmethod
    async def _remove_key(profile: AgentConfigEntityDocument) -> None:
        config_data = {key: value for key, value in profile.config_data.items() if key != PROFILE_CRON_KEY}
        await AgentConfigEntityDocument.replace_config_data_if_unchanged(profile.id, profile.config_data, config_data)
