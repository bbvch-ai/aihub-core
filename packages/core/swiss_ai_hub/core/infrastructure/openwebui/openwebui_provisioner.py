import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import LockError
from scim2_client.engines.httpx import AsyncSCIMClient
from scim2_client.errors import SCIMResponseError
from scim2_models import Group, User

from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.keycloak.models.keycloak_user import KeycloakUser
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_OPENWEBUI_ACCESS_RULES, SYS_ADMIN_ROLE
from swiss_ai_hub.core.events.agent.user.chat_feature import ChatFeature
from swiss_ai_hub.core.i18n.locale_handler import LocaleHandler
from swiss_ai_hub.core.i18n.locale_string import LocaleString
from swiss_ai_hub.core.infrastructure.litellm.lite_llm_proxy_settings import LiteLLMProxySettings
from swiss_ai_hub.core.infrastructure.openwebui.access_grant import AccessGrant
from swiss_ai_hub.core.infrastructure.openwebui.available_model import AvailableModel
from swiss_ai_hub.core.infrastructure.openwebui.online_agent import OnlineAgent
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_client import OpenWebuiClient
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_group_access import (
    AIHUB_GROUP_PREFIX,
    OpenWebuiGroupAccess,
    RoleAccessRules,
    TenantAccessRules,
)
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_knowledge_sync import OpenWebuiKnowledgeSync
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_settings import OpenWebuiSettings
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.access.entities.user_tenant_role_entity import UserTenantRoleEntity
from swiss_ai_hub.core.persistence.agents.agent_class_entity import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.persistence.openwebui.openwebui_account_entity import OpenWebuiAccountEntity

logger = logging.getLogger(__name__)

# Pre-0.11.3 preset id prefixes. OpenWebUI 0.11.3 made an unregistered base_model_id admin-only
# (see _build_model_data / _build_llm_model_data below), so provisioning switched to registering the
# raw pipe/LiteLLM id directly as a base row instead of a preset pointing at it from one hop above.
# Kept only so _delete_legacy_preset_models can clean up presets created by prior versions of this
# provisioner — remove both the constants and that method once every deployment has synced past the
# change (one release after this ships).
AIHUB_AGENT_PREFIX = "aihub-agent-"
AIHUB_LLM_MODEL_PREFIX = "aihub-model-"

# Marks a base-registry row (base_model_id is None) as managed by this provisioner, so a sync can
# tell it apart from a base row a human created directly in the OpenWebUI workspace. See
# _build_model_data / _build_llm_model_data.
AIHUB_MANAGED_META_KEY = "aihub_managed"

# The function-calling mode provisioned onto every agent row and onto every LLM row whose LiteLLM
# model_info doesn't declare FUNCTION_CALLING_MODEL_INFO_KEY (see _build_model_data /
# _build_llm_model_data for why legacy). The diffs compare stored rows against the provisioned value,
# so a changed value — or an admin's manual edit — is reconciled on the next sync; without that
# check only brand-new rows would pick it up, since name is otherwise the sole field either diff
# reconciles for an already-existing row.
_DEFAULT_FUNCTION_CALLING = "legacy"

# Our OpenWebUI filters that run on agent models only. They are registered non-global (`global: false` in
# their frontmatter) and attached per row through `meta.filterIds`, so plain LLM chats never load them.
AGENT_FILTER_IDS = ("aihub-feature-filter", "aihub-title-filter")

# Retrieval settings enforced on every provisioning run. OpenWebUI persists its config in its own database and
# prefers the stored value over the compose env var, so a setting changed after the first boot only reaches an
# existing deployment through its admin API. Uploads are not embedded: OpenWebUI answers plain LLM chats in
# full-context mode, which never reads the embeddings, and agents read attached files themselves.
RETRIEVAL_SETTINGS: dict[str, Any] = {"BYPASS_EMBEDDING_AND_RETRIEVAL": True}

# LiteLLM model_info key through which a model opts out of _DEFAULT_FUNCTION_CALLING (e.g. Kimi-K2.6
# declares "native"). LiteLLM passes custom model_info keys through /v1/model/info unchanged.
FUNCTION_CALLING_MODEL_INFO_KEY = "aihub_openwebui_function_calling"

# LiteLLM model_info key that is false for a model built for one job (the MinerU OCR model): it is served over the chat
# API but cannot hold a conversation. Only an explicit false counts, as in the API's ModelDto.is_general_purpose.
GENERAL_PURPOSE_MODEL_INFO_KEY = "aihub_general_purpose"

# Prefix of an agent's own base-registry id (e.g. "aihub-pipeline.RAGAgent.picasso-2"), as opposed
# to an LLM model's (e.g. "text-generation/Kimi-K2.6") — the two managed-row shapes base-row syncs
# and grant parsing need to tell apart now that both live in the same base-model registry.
AGENT_PIPE_ID_PREFIX = "aihub-pipeline."

_LOCK_TIMEOUT = 60
# The group critical section lists all SCIM groups/users + all Keycloak users and then issues one
# membership update per group, so it can run for a while on large tenants. Its lock TTL must comfortably
# exceed that worst case, otherwise the lock auto-expires mid-run and a second sync can race it.
_GROUPS_LOCK_TTL = 600

type AiHubToOwuiUserIdMapping = dict[str, str]
"""Maps AI-Hub user IDs (keys) to OpenWebUI user IDs (values), matched by email or SCIM external id."""

type DesiredGroupMembers = dict[str, list[str]]
"""Maps an ``aihub:{tenant}:{role}`` group name to the AI-Hub user IDs that belong in it.

Besides one group per tenant role, every tenant has an ``aihub:{tenant}:AIHubSysAdmin`` group holding the sysadmins
acting in it, since a sysadmin uses every agent without any tenant role."""


class OpenWebuiProvisioner:
    def __init__(self, *, redis: Redis) -> None:
        self._settings = OpenWebuiSettings()
        self._openwebui = OpenWebuiClient(
            base_url=self._settings.BASE_URL,
            secret_key=self._settings.SECRET_KEY.get_secret_value(),
            scim_token=self._settings.SCIM_TOKEN.get_secret_value(),
            service_account_id=self._settings.SERVICE_ACCOUNT_ID,
        )
        self._redis = redis
        self._knowledge = OpenWebuiKnowledgeSync(self._openwebui, self._settings.MODEL_NAME_LOCALE)

    @asynccontextmanager
    async def _sync_lock(
        self, key: str, *, blocking: bool = False, ttl: int = _LOCK_TIMEOUT, wait: int = _LOCK_TIMEOUT
    ) -> AsyncIterator[bool]:
        """Acquires a Redis lock for the given key.

        ``blocking=False`` (default): skip the work if another instance holds it — used for whole-sync
        operations that are safe to drop because the holder already covers the same work.
        ``blocking=True``: wait up to ``wait`` seconds for the holder to finish — used for the group
        critical section, which must run rather than be skipped, but must never run concurrently.

        ``ttl`` is the lock's auto-expiry and must exceed the worst-case runtime of the protected work,
        otherwise the lock expires mid-run and a second caller can acquire it. ``wait`` only bounds how
        long a blocking caller waits, so the two are decoupled.
        """
        lock = self._redis.lock(key, timeout=ttl)
        blocking_timeout = wait if blocking else None
        if not await lock.acquire(blocking=blocking, blocking_timeout=blocking_timeout):
            logger.debug("OpenWebUI %s skipped: another instance is syncing", key.rsplit(":", 1)[-1])
            yield False
            return
        try:
            yield True
        finally:
            try:
                await lock.release()
            except LockError:
                # The lock auto-expired (work outran its TTL) and may now be held by another caller;
                # don't let the release failure mask the outcome of the work we just did.
                logger.warning("OpenWebUI sync lock '%s' expired before release; consider raising its TTL", key)

    async def provision(self) -> None:
        async with self._sync_lock("openwebui:sync:provision") as acquired:
            if not acquired:
                return
            logger.info("Starting OpenWebUI provisioning...")

            async with httpx.AsyncClient(timeout=30.0) as http:
                await self._openwebui.update_retrieval_config(http, RETRIEVAL_SETTINGS)
                await self._sync_groups()
                await self._sync_workspace_models(http, await self._get_known_online_agents())
                await self._sync_llm_workspace_models(http, await self._get_available_llm_models())
                await self._sync_access_grants(http)
                await self._sync_knowledge_entries(http)

            logger.info("OpenWebUI provisioning completed")

    async def sync_agents(self, online_agents: list[OnlineAgent]) -> None:
        async with self._sync_lock("openwebui:sync:agents") as acquired:
            if not acquired:
                return
            async with httpx.AsyncClient(timeout=30.0) as http:
                await self._sync_workspace_models(http, online_agents)
                await self._sync_access_grants(http)

            logger.info(f"OpenWebUI sync: Updated {len(online_agents)} agent workspace models")

    async def sync_known_agents(self) -> None:
        """Reconciles workspace models against the currently-known online agents in the DB.

        Lets agent-config mutations (create/rename/delete) reflect in the OpenWebUI model picker
        immediately instead of waiting for the next periodic discovery cycle.
        """
        await self.sync_agents(await self._get_known_online_agents())

    async def sync_access(self) -> None:
        """Waits for a running access sync instead of dropping this one.

        The running sync may have read its users, roles and accounts before the change that triggered
        this call — a user's first role, for instance — so skipping here would leave that change unapplied
        until some unrelated change happens to trigger another sync.
        """
        async with self._sync_lock(
            "openwebui:sync:access", blocking=True, ttl=_GROUPS_LOCK_TTL, wait=_GROUPS_LOCK_TTL
        ) as acquired:
            if not acquired:
                logger.warning("OpenWebUI access sync skipped: timed out waiting for the access-sync lock")
                return
            async with httpx.AsyncClient(timeout=30.0) as http:
                await self._sync_groups()
                await self._sync_access_grants(http)
                await self._sync_knowledge_entries(http)

    async def sync_knowledge(self) -> None:
        """Reconciles the knowledge entries users reference with `#` against our live collections."""
        async with self._sync_lock("openwebui:sync:knowledge") as acquired:
            if not acquired:
                return
            async with httpx.AsyncClient(timeout=30.0) as http:
                await self._sync_knowledge_entries(http)

    @property
    def model_name_locale(self) -> str:
        """Locale used to render the single name OpenWebUI stores per workspace model."""
        return self._settings.MODEL_NAME_LOCALE

    def _resolve_display_name(self, name: LocaleString, agent_id: str) -> str:
        if not (name.de or name.en or name.fr or name.it):
            return agent_id
        return LocaleHandler(self.model_name_locale).extract(name)

    async def _get_known_online_agents(self) -> list[OnlineAgent]:
        """Queries the DB for agent instances whose class was recently discovered."""
        class_entities = await AgentClassEntity.get_online_conversational()
        if not class_entities:
            return []

        class_by_name = {ce.agent_class: ce for ce in class_entities}
        all_configs = await AgentConfigEntityDocument.find_for_classes(list(class_by_name))

        return [
            OnlineAgent(
                agent_class=config.agent_class,
                agent_id=config.agent_id,
                display_name=self._resolve_display_name(config.name, config.agent_id),
                supported_features=class_by_name[config.agent_class].features_offered_by(config.config_data),
            )
            for config in all_configs
        ]

    async def _get_available_llm_models(self) -> list[AvailableModel]:
        """Queries LiteLLM for chat-capable models eligible to appear in the OpenWebUI picker.

        Filters on ``mode == "chat"`` rather than the capability prefix so non-chat models
        (embedding/rerank/transcription/image) never reach the chat picker. It also leaves out a model whose
        ``aihub_general_purpose`` is false: without a row OpenWebUI offers it to its admins only, and a row synced
        earlier is deleted as an orphan.
        """
        response = await LiteLLMProxySettings().httpx_aclient.get("/v1/model/info")
        response.raise_for_status()
        data = response.json()["data"]

        models: list[AvailableModel] = []
        for entry in data:
            model_info = entry.get("model_info", {})
            if model_info.get("mode") != "chat":
                continue
            if model_info.get(GENERAL_PURPOSE_MODEL_INFO_KEY) is False:
                continue
            capability, _, name = entry["model_name"].partition("/")
            if not name:
                continue
            models.append(
                AvailableModel(
                    capability=capability,
                    name=name,
                    display_name=name,
                    function_calling=model_info.get(FUNCTION_CALLING_MODEL_INFO_KEY, _DEFAULT_FUNCTION_CALLING),
                )
            )
        return models

    # ------------------------------------------------------------------
    # Group sync
    # ------------------------------------------------------------------

    @staticmethod
    def _build_desired_groups(
        tenants: list[dict[str, Any]], roles_by_tenant: dict[str, list[dict[str, Any]]]
    ) -> set[str]:
        groups: set[str] = set()
        for tenant in tenants:
            tenant_name = tenant["name"]
            for role in roles_by_tenant.get(tenant_name, []):
                groups.add(f"{AIHUB_GROUP_PREFIX}{tenant_name}:{role['name']}")
            groups.add(f"{AIHUB_GROUP_PREFIX}{tenant_name}:{SYS_ADMIN_ROLE}")
        return groups

    @staticmethod
    def _build_user_id_mapping(aihub_users: list[dict[str, str]], owui_users: list[User]) -> AiHubToOwuiUserIdMapping:
        """Maps AI-Hub user IDs to OpenWebUI user IDs via email, falling back to the SCIM external id.

        OpenWebUI never updates an account's email on login, so after an email change in Keycloak only
        the external id (the Keycloak ``sub`` the provisioner created the account with) still matches.
        """
        owui_by_email = {u.user_name: u.id for u in owui_users if u.user_name and u.id}
        owui_by_external_id = {u.external_id: u.id for u in owui_users if u.external_id and u.id}
        mapping: AiHubToOwuiUserIdMapping = {}
        for user in aihub_users:
            owui_id = owui_by_email.get(user["email"]) or owui_by_external_id.get(user["id"])
            if owui_id:
                mapping[user["id"]] = owui_id
        return mapping

    @staticmethod
    async def _get_active_user_ids(tenant_id: str) -> set[str]:
        return await KeycloakAdminService.get_user_ids_with_active_tenant(tenant_id)

    async def _build_desired_memberships(
        self,
        tenants: list[dict[str, Any]],
        roles_by_tenant: dict[str, list[dict[str, Any]]],
        aihub_groups: dict[str, Group],
        enabled_user_ids: set[str],
    ) -> DesiredGroupMembers:
        """Only users whose active tenant is the group's tenant belong in it, matching the tenant they act in.

        Only enabled users belong anywhere: a user disabled in Keycloak keeps their active tenant and their OpenWebUI
        session, and these groups are what offer them models there. The sysadmin group is written after the role
        groups, so a tenant role that happens to share its name never adds that role's holders to it.
        """
        sys_admin_ids = await KeycloakAdminService.get_user_ids_with_realm_role(SYS_ADMIN_ROLE)
        desired: DesiredGroupMembers = {}
        for tenant in tenants:
            tenant_id = tenant["id"]
            active_user_ids = await self._get_active_user_ids(tenant_id) & enabled_user_ids

            for role_data in roles_by_tenant.get(tenant["name"], []):
                group_name = f"{AIHUB_GROUP_PREFIX}{tenant['name']}:{role_data['name']}"
                if group_name not in aihub_groups:
                    continue

                member_ids = await UserTenantRoleEntity.get_user_ids_with_role(tenant_id, role_data["name"])
                desired[group_name] = [user_id for user_id in member_ids if user_id in active_user_ids]

            sys_admin_group_name = f"{AIHUB_GROUP_PREFIX}{tenant['name']}:{SYS_ADMIN_ROLE}"
            if sys_admin_group_name in aihub_groups:
                desired[sys_admin_group_name] = sorted(sys_admin_ids & active_user_ids)
        return desired

    async def _provision_missing_accounts(
        self,
        keycloak_users: list[KeycloakUser],
        group_member_ids: set[str],
        user_id_mapping: AiHubToOwuiUserIdMapping,
        scim: AsyncSCIMClient | None = None,
    ) -> AiHubToOwuiUserIdMapping:
        """Creates the OpenWebUI account of every user about to join a group who has not opened the chat yet.

        OpenWebUI otherwise creates the account on the user's first chat login, which usually comes after
        the sync their first role triggered — that sync then finds no account to put into the role's group,
        and since OpenWebUI 0.11.3 no signup webhook reaches the API to trigger another one, the user would
        see an empty model picker until an unrelated change resyncs. The chat login later links to this
        account by the Keycloak ``sub`` passed as its external id.

        Only group members get one: an account without a group sees no model, and a user without an active
        tenant or role yet joins a group through the sync that setting either of them triggers. A sysadmin with
        an active tenant is a member of that tenant's sysadmin group, so they get one without any tenant role.
        """
        provisioned: AiHubToOwuiUserIdMapping = {}
        for user in keycloak_users:
            if user.id in user_id_mapping or user.id not in group_member_ids or not user.email or not user.enabled:
                continue
            account_id = await self._create_account(user, scim)
            if account_id:
                provisioned[user.id] = account_id
        return provisioned

    async def _create_account(self, user: KeycloakUser, scim: AsyncSCIMClient | None) -> str | None:
        """Returns None when OpenWebUI cannot hold this one user, so the sync still reaches everyone else.

        SCIM only accepts deliverable addresses, and the seeded superuser of a k8s instance has a ``.local`` one.
        Since every sysadmin joins a group, aborting here stopped the group sync for all users. The skipped user
        stays out of the groups until their address or account is fixed; unreachable OpenWebUI still fails the sync.
        """
        try:
            account = await self._openwebui.create_user(
                email=user.email, display_name=user.name, external_id=user.id, scim=scim
            )
        except (ValidationError, SCIMResponseError) as error:
            logger.warning(
                "OpenWebUI account for Keycloak user %s not created, left out of the groups: %s", user.id, error
            )
            return None
        return account.id

    async def _sync_group_memberships(
        self,
        desired_members: DesiredGroupMembers,
        aihub_groups: dict[str, Group],
        user_id_mapping: AiHubToOwuiUserIdMapping,
        scim: AsyncSCIMClient | None = None,
    ) -> None:
        for group_name, aihub_user_ids in desired_members.items():
            owui_member_ids = [user_id_mapping[uid] for uid in aihub_user_ids if uid in user_id_mapping]
            await self._openwebui.update_group_members(aihub_groups[group_name].id, owui_member_ids, scim=scim)

    async def _sync_groups(self) -> None:
        """Serializes group reconciliation across all callers (``provision`` and ``sync_access``).

        ``create_group`` is not atomic at the SCIM layer, so two concurrent ``_sync_groups`` runs would
        both observe a group as missing and each create it, yielding duplicate same-named groups. This
        dedicated blocking lock guarantees the create/delete section runs one-at-a-time across processes.
        """
        async with self._sync_lock("openwebui:sync:groups", blocking=True, ttl=_GROUPS_LOCK_TTL) as acquired:
            if not acquired:
                logger.warning("OpenWebUI group sync skipped: timed out waiting for the group-sync lock")
                return
            await self._sync_groups_locked()

    async def _sync_groups_locked(self) -> None:
        tenants = [
            {"name": t.name, "id": str(t.id), "access_rules": t.access_rules}
            for t in await TenantMetadataEntity.get_all_metadata()
        ]

        roles_by_tenant: dict[str, list[dict[str, Any]]] = {}
        for tenant in tenants:
            roles = await RoleEntity.get_roles_for_tenant(tenant["id"])
            roles_by_tenant[tenant["name"]] = [{"name": r.name, "access_rules": r.access_rules} for r in roles]

        desired = self._build_desired_groups(tenants, roles_by_tenant)

        async with self._openwebui.scim_session() as scim:
            existing_groups = await self._openwebui.list_groups(scim=scim)
            aihub_groups: dict[str, Group] = {
                g.display_name: g for g in existing_groups if (g.display_name or "").startswith(AIHUB_GROUP_PREFIX)
            }

            for name in desired - set(aihub_groups.keys()):
                created = await self._openwebui.create_group(name, scim=scim)
                aihub_groups[name] = created
                logger.info(f"OpenWebUI: Created group '{name}'")

            for name in set(aihub_groups.keys()) - desired:
                await self._openwebui.delete_group(aihub_groups.pop(name).id, scim=scim)
                logger.info(f"OpenWebUI: Deleted orphaned group '{name}'")

            owui_users = await self._openwebui.list_users(scim=scim)
            keycloak_users = await KeycloakAdminService.get_all_users()
            aihub_users = [{"id": u.id, "email": u.email} for u in keycloak_users]
            user_id_mapping = self._build_user_id_mapping(aihub_users, owui_users)
            enabled_user_ids = {user.id for user in keycloak_users if user.enabled}
            desired_members = await self._build_desired_memberships(
                tenants, roles_by_tenant, aihub_groups, enabled_user_ids
            )
            group_member_ids = {uid for member_ids in desired_members.values() for uid in member_ids}
            user_id_mapping |= await self._provision_missing_accounts(
                keycloak_users, group_member_ids, user_id_mapping, scim=scim
            )
            await OpenWebuiAccountEntity.record_all(user_id_mapping)

            await self._sync_group_memberships(desired_members, aihub_groups, user_id_mapping, scim=scim)

    # ------------------------------------------------------------------
    # Workspace model sync
    # ------------------------------------------------------------------

    @staticmethod
    def _base_model_id(agent_class: str, agent_id: str) -> str:
        return f"{AGENT_PIPE_ID_PREFIX}{agent_class}.{agent_id}"

    @staticmethod
    def _agent_capabilities(agent: OnlineAgent) -> dict[str, bool]:
        """Shows exactly the native toggles the agent's blueprint supports, and switches OpenWebUI's memory off.

        Every native toggle is written, on or off, because OpenWebUI treats a missing capability as enabled.
        Memory is off because OpenWebUI would otherwise inject its own memories into the prompt next to the
        ones our agents recall themselves, and file context is off because our agents read the attached files
        themselves instead of receiving OpenWebUI's injected copy. The terminal selector is off because agents run
        their own sandbox tools and the pipe ignores the chosen terminal, while OpenWebUI would still run its own
        terminal tools around the agent and hide the Code Interpreter toggle while a terminal is selected.
        """
        capabilities = {feature.openwebui_capability: False for feature in ChatFeature if feature.openwebui_capability}
        for feature in agent.supported_features:
            if feature.openwebui_capability:
                capabilities[feature.openwebui_capability] = True
        return {**capabilities, "memory": False, "file_context": False, "terminal": False}

    @staticmethod
    def _agent_filter_ids(agent: OnlineAgent) -> list[str]:
        """Our agent filters, plus one toggle filter per supported feature OpenWebUI has no native toggle for."""
        toggle_filter_ids = sorted(
            feature.openwebui_toggle_filter_id
            for feature in agent.supported_features
            if feature.openwebui_capability is None
        )
        return [*AGENT_FILTER_IDS, *toggle_filter_ids]

    def _build_model_data(self, agent: OnlineAgent) -> dict[str, Any]:
        """Registers the raw agent pipe id directly as a base-registry row (no base_model_id).

        OpenWebUI 0.11.3 made ``has_base_model_access`` deny everyone but admins through a
        ``base_model_id`` with no registry row of its own — the opposite of 0.9.x, which treated an
        unregistered base as a gate-free raw provider model. A preset pointing at the pipe id from one
        hop above no longer routes for non-admins, so the pipe id itself must carry the grant instead.

        The row is the agent's whole description in OpenWebUI: which native toggles it shows, and which
        of our filters run for it (see ``_agent_capabilities`` and ``_agent_filter_ids``). The feature
        filter takes the toggles out of every request before OpenWebUI acts on them, so OpenWebUI runs
        none of its own web search, image generation or code interpreter for agents whatever the
        function-calling mode. ``function_calling: "legacy"`` keeps OpenWebUI from handing the pipe
        builtin tool specs it has nothing to invoke; see ``_build_llm_model_data`` for the mode itself.
        """
        return {
            "id": self._base_model_id(agent.agent_class, agent.agent_id),
            "name": agent.display_name,
            "meta": {
                "description": f"AI-Hub agent: {agent.agent_class}/{agent.agent_id}",
                AIHUB_MANAGED_META_KEY: True,
                "capabilities": self._agent_capabilities(agent),
                "filterIds": self._agent_filter_ids(agent),
            },
            "params": {"function_calling": _DEFAULT_FUNCTION_CALLING},
        }

    async def _build_update_data(self, http: httpx.AsyncClient, agent: OnlineAgent) -> dict[str, Any]:
        """Overlays the fields AI-Hub manages onto the stored model instead of replacing it.

        ``/models/model/update`` writes every column of ``ModelForm``, so posting a freshly built
        payload would drop whatever the workspace holds — every ``meta``/``params`` key this
        provisioner doesn't itself write (a human-set ``capabilities`` entry, an admin-tuned
        ``params.temperature``, …). The stored model is read back through ``get_model`` rather than
        reused from ``list_models``: the listing hands back ``/static/favicon.png`` in place of the
        stored ``profile_image_url``, so merging from it would overwrite a custom icon with the
        placeholder.
        """
        desired = self._build_model_data(agent)
        stored = await self._openwebui.get_model(http, desired["id"])
        stored_meta = stored.get("meta") or {}
        return {
            **desired,
            "meta": {
                **stored_meta,
                **desired["meta"],
                "capabilities": {**(stored_meta.get("capabilities") or {}), **desired["meta"]["capabilities"]},
            },
            "params": {**(stored.get("params") or {}), **desired["params"]},
        }

    @staticmethod
    def _compute_model_diff(
        online_agents: list[OnlineAgent], existing_models: dict[str, dict[str, Any]]
    ) -> tuple[list[OnlineAgent], list[OnlineAgent], set[str]]:
        """Returns (models_to_create, models_to_update, model_ids_to_delete).

        An agent is updated when any field this provisioner owns drifted from the stored row: the name
        (e.g. after a rename), the capabilities or filters derived from its supported features, or the
        function-calling mode. A provisioner default or a blueprint's features that change after a row
        was synced must still reach that row, and an admin's manual edit is reverted. Access grants are
        reconciled separately by _sync_access_grants.
        """
        desired_ids: set[str] = set()
        to_create: list[OnlineAgent] = []
        to_update: list[OnlineAgent] = []
        for agent in online_agents:
            model_id = OpenWebuiProvisioner._base_model_id(agent.agent_class, agent.agent_id)
            desired_ids.add(model_id)
            existing = existing_models.get(model_id)
            if existing is None:
                to_create.append(agent)
                continue
            if existing.get("name") != agent.display_name or OpenWebuiProvisioner._managed_fields_drifted(
                agent, existing
            ):
                to_update.append(agent)
        to_delete = set(existing_models) - desired_ids
        return to_create, to_update, to_delete

    @staticmethod
    def _managed_fields_drifted(agent: OnlineAgent, existing: dict[str, Any]) -> bool:
        stored_meta = existing.get("meta") or {}
        stored_capabilities = stored_meta.get("capabilities") or {}
        capabilities_drifted = any(
            stored_capabilities.get(name) != value
            for name, value in OpenWebuiProvisioner._agent_capabilities(agent).items()
        )
        filters_drifted = stored_meta.get("filterIds") != OpenWebuiProvisioner._agent_filter_ids(agent)
        function_calling_drifted = existing.get("params", {}).get("function_calling") != _DEFAULT_FUNCTION_CALLING
        return capabilities_drifted or filters_drifted or function_calling_drifted

    async def _sync_workspace_models(self, http: httpx.AsyncClient, online_agents: list[OnlineAgent]) -> None:
        """Reconciles agent pipe ids in the base-model registry (see ``_build_model_data``).

        Reads ``list_base_models`` rather than ``list_models``: a managed row has no
        ``base_model_id``, which is exactly what ``list_models``'s search filters out (and what makes
        it invisible to the Workspace UI too — see ``OpenWebuiClient.list_base_models``).
        """
        existing_rows = await self._openwebui.list_base_models(http)
        existing_aihub = {
            m["id"]: m
            for m in existing_rows
            if m.get("id", "").startswith(AGENT_PIPE_ID_PREFIX) and m.get("meta", {}).get(AIHUB_MANAGED_META_KEY)
        }

        to_create, to_update, to_delete = self._compute_model_diff(online_agents, existing_aihub)

        if not online_agents and to_delete:
            logger.warning(
                f"OpenWebUI: Skipping deletion of {len(to_delete)} workspace models — no agent class is "
                f"online, which reads as agent downtime rather than deprovisioning"
            )
            to_delete = set()

        for agent in to_create:
            model_data = self._build_model_data(agent)
            await self._openwebui.create_model(http, model_data)
            logger.info(f"OpenWebUI: Created workspace model '{model_data['id']}'")

        for agent in to_update:
            model_data = await self._build_update_data(http, agent)
            await self._openwebui.update_model(http, model_data)
            logger.info(f"OpenWebUI: Updated workspace model '{model_data['id']}' ('{agent.display_name}')")

        for model_id in to_delete:
            await self._openwebui.delete_model(http, model_id)
            logger.info(f"OpenWebUI: Deleted workspace model '{model_id}'")

    # ------------------------------------------------------------------
    # LLM model sync
    # ------------------------------------------------------------------

    def _build_llm_model_data(self, model: AvailableModel) -> dict[str, Any]:
        """Registers the raw LiteLLM model id directly as a base-registry row (no base_model_id).

        See ``_build_model_data`` for why: 0.11.3 denies non-admins through any unregistered
        ``base_model_id``, so the raw id itself must carry the grant now instead of a preset above it.

        ``function_calling`` comes from the model's LiteLLM ``model_info``
        (``FUNCTION_CALLING_MODEL_INFO_KEY``) and defaults to ``"legacy"``. 0.11.3 defaults every row to
        Native, where OpenWebUI's built-in image generation/web search/code interpreter stop running
        server-side and instead get offered to the model as a ``generate_image``/``search_web``/
        ``execute_code`` tool, on the hope it chooses to call it. That hope doesn't hold reliably: the
        same model (gemma) both succeeded and failed at spontaneously calling ``generate_image`` across
        otherwise-identical requests — see issue aihub-core-private#240. Legacy restores the pre-0.11.3
        behavior where OpenWebUI performs the action itself. It costs Open Terminal (a direct tool
        server) its native ``tool_calls``, falling back to one task-model-parsed tool per turn — which is
        why a model reliable at tool calling (Kimi-K2.6) declares ``"native"`` instead. A user can still
        override the mode for one conversation in that chat's Advanced Params.
        """
        return {
            "id": model.litellm_name,
            "name": model.display_name,
            "meta": {
                "description": f"AI-Hub model: {model.litellm_name}",
                AIHUB_MANAGED_META_KEY: True,
            },
            "params": {"function_calling": model.function_calling},
        }

    async def _sync_llm_workspace_models(self, http: httpx.AsyncClient, models: list[AvailableModel]) -> None:
        """Reconciles LLM model ids in the base-model registry (see ``_build_llm_model_data``).

        Reads ``list_base_models`` rather than ``list_models`` — see ``_sync_workspace_models``.

        A row is updated when its stored name drifted, or its stored function-calling mode differs
        from the model's own ``function_calling`` — see ``_compute_model_diff``'s docstring for why the
        latter check exists (a changed value would otherwise never reach an already-synced row). This
        also reverts a mode an admin set by hand in the OpenWebUI admin panel; the LiteLLM model_info
        is the place to change it.
        """
        existing_rows = await self._openwebui.list_base_models(http)
        existing_aihub = {
            m["id"]: m
            for m in existing_rows
            if not m.get("id", "").startswith(AGENT_PIPE_ID_PREFIX) and m.get("meta", {}).get(AIHUB_MANAGED_META_KEY)
        }

        desired = {model.litellm_name: model for model in models}

        for model_id, model in desired.items():
            existing = existing_aihub.get(model_id)
            if existing is None:
                await self._openwebui.create_model(http, self._build_llm_model_data(model))
                logger.info(f"OpenWebUI: Created LLM workspace model '{model_id}'")
            elif (
                existing.get("name") != model.display_name
                or existing.get("params", {}).get("function_calling") != model.function_calling
            ):
                await self._openwebui.update_model(http, self._build_llm_model_data(model))
                logger.info(f"OpenWebUI: Updated LLM workspace model '{model_id}'")

        for model_id in set(existing_aihub) - set(desired):
            await self._openwebui.delete_model(http, model_id)
            logger.info(f"OpenWebUI: Deleted LLM workspace model '{model_id}'")

    # ------------------------------------------------------------------
    # Access grant computation
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_access_for_model(
        agent_class: str,
        agent_id: str,
        groups: list[Group],
        tenant_rules: TenantAccessRules,
        role_rules: RoleAccessRules,
    ) -> list[AccessGrant]:
        """Computes which groups should have read access to a given agent workspace model."""
        return OpenWebuiGroupAccess.read_grants(
            groups, tenant_rules, role_rules, lambda checker: checker.has_access_to_agent(agent_class, agent_id)
        )

    @staticmethod
    def _compute_access_for_llm_model(
        capability: str,
        name: str,
        groups: list[Group],
        tenant_rules: TenantAccessRules,
        role_rules: RoleAccessRules,
    ) -> list[AccessGrant]:
        """Computes which groups should have read access to a given LLM workspace model."""
        return OpenWebuiGroupAccess.read_grants(
            groups, tenant_rules, role_rules, lambda checker: checker.has_access_to_model(capability, name)
        )

    @staticmethod
    def _parse_agent_from_model(model: dict[str, Any]) -> tuple[str, str] | None:
        """Extracts (agent_class, agent_id) from a managed base row's own id.

        Ids no longer carry a ``base_model_id`` hop to read this from — the row's ``id`` *is* the
        pipe id now (see ``_build_model_data``).
        """
        model_id = model.get("id", "")
        if not model_id.startswith(AGENT_PIPE_ID_PREFIX):
            return None
        parts = model_id[len(AGENT_PIPE_ID_PREFIX) :].split(".", 1)
        return (parts[0], parts[1]) if len(parts) == 2 else None

    @staticmethod
    def _parse_llm_from_model(model: dict[str, Any]) -> tuple[str, str] | None:
        """Extracts (capability, name) from a managed base row's own id — see ``_parse_agent_from_model``."""
        capability, _, name = model.get("id", "").partition("/")
        return (capability, name) if capability and name else None

    def _compute_grants_for_managed_model(
        self,
        model: dict[str, Any],
        groups: list[Group],
        tenant_rules: TenantAccessRules,
        role_rules: RoleAccessRules,
    ) -> list[AccessGrant] | None:
        """Dispatches grant computation by id shape; returns None for unparseable models."""
        model_id = model.get("id", "")
        if model_id.startswith(AGENT_PIPE_ID_PREFIX):
            parsed = self._parse_agent_from_model(model)
            return self._compute_access_for_model(*parsed, groups, tenant_rules, role_rules) if parsed else None
        parsed = self._parse_llm_from_model(model)
        return self._compute_access_for_llm_model(*parsed, groups, tenant_rules, role_rules) if parsed else None

    @staticmethod
    async def _build_role_rules() -> RoleAccessRules:
        """Keys rules by (tenant display name, role name) so same-named roles in different tenants
        stay distinct. The tenant display name matches the ``aihub:{tenant}:{role}`` group naming and
        the ``tenant_rules`` keying, so the lookup in ``_compute_access_for_*`` lines up.

        Each tenant's sysadmin group is added last, so its rules win over a tenant role of the same name."""
        tenant_name_by_id = {str(tenant.id): tenant.name for tenant in await TenantMetadataEntity.get_all_metadata()}
        role_rules: RoleAccessRules = {
            (tenant_name_by_id[role.tenant_id], role.name): list(role.access_rules)
            for role in await RoleEntity.list_all()
            if role.tenant_id in tenant_name_by_id
        }
        for tenant_name in tenant_name_by_id.values():
            role_rules[(tenant_name, SYS_ADMIN_ROLE)] = list(SYS_ADMIN_OPENWEBUI_ACCESS_RULES)
        return role_rules

    async def _delete_legacy_preset_models(self, http: httpx.AsyncClient) -> None:
        """One-time migration: removes pre-0.11.3 ``aihub-agent-*`` / ``aihub-model-*`` preset rows.

        Those pointed ``base_model_id`` at an unregistered raw id; provisioning now registers that
        raw id directly as a base row instead (see ``_build_model_data`` / ``_build_llm_model_data``),
        so a preset left behind by a prior version of this provisioner would otherwise sit alongside
        its replacement and double up the picker. Safe to remove once every deployment has synced
        past the change (see the comment on ``AIHUB_AGENT_PREFIX`` / ``AIHUB_LLM_MODEL_PREFIX``).
        """
        existing_models = await self._openwebui.list_models(http)
        legacy_ids = [
            m["id"] for m in existing_models if m.get("id", "").startswith((AIHUB_AGENT_PREFIX, AIHUB_LLM_MODEL_PREFIX))
        ]
        for model_id in legacy_ids:
            await self._openwebui.delete_model(http, model_id)
            logger.info(
                f"OpenWebUI: Deleted legacy preset model '{model_id}' (superseded by direct base-row registration)"
            )

    async def _sync_knowledge_entries(self, http: httpx.AsyncClient) -> None:
        async with self._openwebui.scim_session() as scim:
            all_groups = await self._openwebui.list_groups(scim=scim)
        aihub_groups = [g for g in all_groups if (g.display_name or "").startswith(AIHUB_GROUP_PREFIX)]
        tenant_rules: TenantAccessRules = {
            t.name: t.access_rules for t in await TenantMetadataEntity.get_all_metadata()
        }
        await self._knowledge.sync(http, aihub_groups, tenant_rules, await self._build_role_rules())

    async def _sync_access_grants(self, http: httpx.AsyncClient) -> None:
        """Recomputes and pushes access grants for every managed base-registry row.

        Reads ``list_base_models`` rather than ``list_models`` — see ``_sync_workspace_models``.
        """
        await self._delete_legacy_preset_models(http)

        existing_rows = await self._openwebui.list_base_models(http)
        aihub_models = [m for m in existing_rows if m.get("meta", {}).get(AIHUB_MANAGED_META_KEY)]

        if not aihub_models:
            return

        async with self._openwebui.scim_session() as scim:
            all_groups = await self._openwebui.list_groups(scim=scim)
        aihub_groups = [g for g in all_groups if (g.display_name or "").startswith(AIHUB_GROUP_PREFIX)]

        if not aihub_groups:
            return

        tenant_rules: TenantAccessRules = {
            t.name: t.access_rules for t in await TenantMetadataEntity.get_all_metadata()
        }
        role_rules = await self._build_role_rules()

        # Limit concurrent HTTP requests to avoid overwhelming OpenWebUI
        semaphore = asyncio.Semaphore(5)

        async def update_single(model: dict[str, Any]) -> None:
            async with semaphore:
                access_control = self._compute_grants_for_managed_model(model, aihub_groups, tenant_rules, role_rules)
                if access_control is None:
                    return
                await self._openwebui.update_model_access(http, model["id"], access_control)

        await asyncio.gather(*[update_single(m) for m in aihub_models])
