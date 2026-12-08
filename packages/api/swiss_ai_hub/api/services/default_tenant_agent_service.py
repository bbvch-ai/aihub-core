import asyncio
import logging
from copy import deepcopy
from typing import Any, ClassVar

import httpx
from fastapi import HTTPException
from openai import APIStatusError
from swiss_ai_hub.core.form import transform_formkit_arrays
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import trace_fn
from swiss_ai_hub.core.persistence import (
    AgentClassEntity,
    AgentConfigEntityDocument,
    DefaultTenantAgentGrant,
    TenantMetadataEntity,
)

from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.model.model_service import ModelService
from swiss_ai_hub.api.util.model_limit_validator import ModelLimitValidator

logger = logging.getLogger(__name__)

type ResolvedProfile = tuple[AgentClassEntity, dict[str, Any]]
type WarningKey = tuple[str | int | tuple[str, ...], ...]


class DefaultTenantAgentService:
    """Creates each new tenant's default Universal Agent assistant once it can work, and removes it with its tenant.

    Runs after every discovery round on the process holding the recorder lease. A tenant stays pending, and is
    retried next round, while Universal Agent is offline or LiteLLM does not list every model the profile names: an
    assistant that cannot answer is worse than none. Once created, the tenant is marked and never looked at again, so
    an admin's edit or deletion of the profile is final. The profile and access saves run on the event loop, because
    the hooks they fire schedule OpenWebUI syncs on it; only side-effect-free reads and the marker go to a thread.
    """

    _warned: ClassVar[set[WarningKey]] = set()
    _reported_foreign: ClassVar[set[tuple[str, str]]] = set()
    _previous_orphans: ClassVar[set[tuple[str, str, str]]] = set()

    @staticmethod
    @trace_fn
    async def reconcile(t: LocaleHandler) -> None:
        """Provides for pending tenants, then sweeps profiles whose tenant is gone; each part fails on its own."""
        try:
            await DefaultTenantAgentService._provide_for_pending(t)
        except Exception:
            logger.exception("Could not provide default assistants this round; the tenants stay pending")
        try:
            await DefaultTenantAgentService._sweep_orphans()
        except Exception:
            DefaultTenantAgentService.forget_sweep_state()
            logger.exception("Could not sweep the default assistants of deleted tenants this round")

    @staticmethod
    def forget_sweep_state() -> None:
        """A profile is deleted only when two consecutive sweeps of this process saw it orphaned; any gap restarts the
        count, so a lease handed over or a failed sweep never deletes on a single sighting."""
        DefaultTenantAgentService._previous_orphans.clear()

    @staticmethod
    @trace_fn
    async def _provide_for_pending(t: LocaleHandler) -> None:
        pending = await DefaultTenantAgentService._pending_tenants()
        if not pending:
            return
        resolved = await DefaultTenantAgentService._resolve_profile(t)
        if resolved is None:
            return
        for tenant in pending:
            try:
                await DefaultTenantAgentService._provide_for(tenant.id, tenant.default_agent_id, resolved, t)
            except Exception:
                logger.exception(f"Could not create the default assistant of tenant '{tenant.id}'; it stays pending")

    @staticmethod
    @trace_fn
    async def _pending_tenants() -> list[TenantMetadataEntity]:
        return await asyncio.to_thread(TenantMetadataEntity.get_tenants_awaiting_default_agent)

    @staticmethod
    @trace_fn
    async def _resolve_profile(t: LocaleHandler) -> ResolvedProfile | None:
        """The online class and the template, once LiteLLM lists every model the template names and the template
        passes the class's checks. None, with a warning once per cause, while anything is missing."""
        class_entity = await DefaultTenantAgentService._online_class()
        if class_entity is None:
            return None
        template = next(
            (
                dict(entry)
                for entry in class_entity.templates
                if entry.get("agent_id") == DefaultTenantAgentGrant.TEMPLATE_ID
            ),
            None,
        )
        if template is None:
            DefaultTenantAgentService._warn_once(
                ("template_missing",),
                f"{DefaultTenantAgentGrant.AGENT_CLASS} publishes no '{DefaultTenantAgentGrant.TEMPLATE_ID}' template; "
                "new tenants wait for their default assistant",
            )
            return None
        if not await DefaultTenantAgentService._template_can_work(class_entity, template, t):
            return None
        DefaultTenantAgentService._clear_warnings()
        return class_entity, template

    @staticmethod
    async def _online_class() -> AgentClassEntity | None:
        class_entity = await AgentClassEntity.get_by_agent_class(DefaultTenantAgentGrant.AGENT_CLASS)
        if class_entity is None:
            DefaultTenantAgentService._warn_once(
                ("class_absent",),
                f"{DefaultTenantAgentGrant.AGENT_CLASS} has never been discovered; new tenants wait for their default "
                "assistant until it runs",
                level=logging.INFO,
            )
            return None
        if not class_entity.is_online_since(await AgentClassEntity.online_threshold()):
            DefaultTenantAgentService._warn_once(
                ("class_offline",),
                f"{DefaultTenantAgentGrant.AGENT_CLASS} is offline; new tenants wait for their default assistant",
            )
            return None
        return class_entity

    @staticmethod
    async def _template_can_work(class_entity: AgentClassEntity, template: dict[str, Any], t: LocaleHandler) -> bool:
        """Whether the template passes the class's own checks and every model it names is listed and fits."""
        try:
            config, _ = await AgentService.validated_instance_config(
                class_entity, DefaultTenantAgentGrant.TEMPLATE_ID, deepcopy(template), t
            )
        except HTTPException as rejection:
            DefaultTenantAgentService._warn_once(
                ("profile_rejected", rejection.status_code),
                f"The '{DefaultTenantAgentGrant.TEMPLATE_ID}' template fails {DefaultTenantAgentGrant.AGENT_CLASS}'s "
                f"checks ({rejection.status_code}); new tenants wait for their default assistant: {rejection.detail}",
            )
            return False
        models = await DefaultTenantAgentService._listed_models()
        if models is None:
            return False
        config = transform_formkit_arrays(config)
        bound = ModelLimitValidator.bound_elements(class_entity.form_elements, config, "")
        missing = ModelLimitValidator.served_violations(bound, set(models))
        if missing:
            names = tuple(sorted(set(missing.values())))
            DefaultTenantAgentService._warn_once(
                ("models_missing", names),
                f"LiteLLM does not list {', '.join(names)}, which the default assistant needs; new tenants wait for it",
            )
            return False
        invalid = ModelLimitValidator.violations_against(bound, config, models, t)
        if invalid:
            DefaultTenantAgentService._warn_once(
                ("profile_invalid", tuple(sorted(invalid))),
                f"The default assistant's settings exceed what its models allow ({'; '.join(invalid.values())}); "
                "new tenants wait for it",
            )
            return False
        return True

    @staticmethod
    async def _listed_models() -> dict[str, Any] | None:
        try:
            catalogue = await ModelService.get_catalog()
        except (APIStatusError, httpx.HTTPError, KeyError, ValueError) as error:
            cause = error.status_code if isinstance(error, APIStatusError) else type(error).__name__
            DefaultTenantAgentService._warn_once(
                ("catalogue_unreachable", cause),
                f"Could not read the model list from LiteLLM ({cause}); new tenants wait for their default assistant",
            )
            return None
        return {model.model_name: model.model_info for model in catalogue}

    @staticmethod
    @trace_fn
    async def _provide_for(tenant_id: str, agent_id: str, resolved: ResolvedProfile, t: LocaleHandler) -> None:
        if await asyncio.to_thread(TenantMetadataEntity.get_metadata_by_tenant_id, tenant_id) is None:
            logger.debug(f"Tenant '{tenant_id}' was deleted before its default assistant was created")
            return
        if not DefaultTenantAgentGrant.ensure_ceiling_rule(tenant_id, agent_id):
            logger.info(
                f"Tenant '{tenant_id}' no longer grants {DefaultTenantAgentGrant.AGENT_CLASS}; "
                "it gets no default assistant"
            )
            await asyncio.to_thread(TenantMetadataEntity.mark_default_agent_created, tenant_id)
            return
        existing = await AgentConfigEntityDocument.find_for_class_and_id(DefaultTenantAgentGrant.AGENT_CLASS, agent_id)
        if existing is None:
            class_entity, template = resolved
            configuration = {**deepcopy(template), "agent_id": agent_id}
            config, config_instance = await AgentService.validated_instance_config(
                class_entity, agent_id, configuration, t
            )
            await AgentService.insert_instance(
                class_entity, agent_id, config, config_instance, default_for_tenant_id=tenant_id
            )
            logger.info(f"Created the default assistant '{agent_id}' of tenant '{tenant_id}'")
        elif existing.default_for_tenant_id != tenant_id:
            DefaultTenantAgentService._report_foreign(tenant_id, agent_id)
            return
        if not DefaultTenantAgentGrant.ensure_role_rule(tenant_id, agent_id):
            logger.info(
                f"Tenant '{tenant_id}' has no {DefaultTenantAgentGrant.ROLE_NAME} role; "
                "its default assistant is granted to no role"
            )
        await asyncio.to_thread(TenantMetadataEntity.mark_default_agent_created, tenant_id)

    @staticmethod
    @trace_fn
    async def _sweep_orphans() -> None:
        """Deletes the default profiles whose tenant is gone or now names another default assistant.

        Guarded against a read that only looks empty: nothing is deleted while no tenant is stored at all, and a
        profile must be seen orphaned in two consecutive sweeps.
        """
        profiles = await AgentConfigEntityDocument.find_default_profiles()
        if not profiles or await asyncio.to_thread(TenantMetadataEntity.count_tenants) == 0:
            DefaultTenantAgentService.forget_sweep_state()
            return
        pairs = await asyncio.to_thread(TenantMetadataEntity.get_default_agent_pairs)
        orphans = {
            (profile.default_for_tenant_id, profile.agent_class, profile.agent_id)
            for profile in profiles
            if (profile.default_for_tenant_id, profile.agent_id) not in pairs
        }
        confirmed = orphans & DefaultTenantAgentService._previous_orphans
        for tenant_id, agent_class, agent_id in sorted(confirmed):
            await DefaultTenantAgentService._delete_orphan(tenant_id, agent_class, agent_id)
        DefaultTenantAgentService._previous_orphans.clear()
        DefaultTenantAgentService._previous_orphans.update(orphans - confirmed)

    @staticmethod
    async def _delete_orphan(tenant_id: str, agent_class: str, agent_id: str) -> None:
        try:
            await AgentService.delete_agent_instance(agent_class, agent_id)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            return
        logger.info(f"Deleted the default assistant '{agent_id}' of deleted tenant '{tenant_id}'")

    @staticmethod
    def _report_foreign(tenant_id: str, agent_id: str) -> None:
        if (tenant_id, agent_id) in DefaultTenantAgentService._reported_foreign:
            return
        DefaultTenantAgentService._reported_foreign.add((tenant_id, agent_id))
        logger.error(
            f"A profile '{DefaultTenantAgentGrant.AGENT_CLASS}/{agent_id}' that is not tenant '{tenant_id}''s default "
            "assistant already exists; the tenant waits until it is removed"
        )

    @staticmethod
    def _warn_once(key: WarningKey, message: str, level: int = logging.WARNING) -> None:
        """Keyed by cause, never by message text, so a cause whose wording varies still warns once per process."""
        if key in DefaultTenantAgentService._warned:
            logger.debug(message)
            return
        DefaultTenantAgentService._warned.add(key)
        logger.log(level, message)

    @staticmethod
    def _clear_warnings() -> None:
        """After a resolve that succeeded, so the same cause warns again if it comes back."""
        DefaultTenantAgentService._warned.clear()
