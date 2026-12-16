"""
Database initialization module for the AI-Hub.

This module provides functions to initialize the database with required initial state,
including tenants, roles, permissions, and other essential entities needed for the hub to operate.
"""

import logging
import os
from datetime import UTC, datetime, timedelta

from keycloak import KeycloakGetError
from mongoengine import DoesNotExist
from redis.asyncio import Redis
from swiss_ai_hub.core.auth import AccessLevel
from swiss_ai_hub.core.auth.keycloak.keycloak_admin_service import KeycloakAdminService
from swiss_ai_hub.core.auth.realm_roles import SYS_ADMIN_ROLE
from swiss_ai_hub.core.auth.superuser_settings import SuperuserSettings
from swiss_ai_hub.core.infrastructure import AIHubSettings, StartupTenantSettings, UserSignupSettings, no_trace
from swiss_ai_hub.core.persistence import DefaultTenantAgentGrant
from swiss_ai_hub.core.persistence.access.entities.bearer_token import BearerToken
from swiss_ai_hub.core.persistence.access.entities.role_entity import RoleEntity
from swiss_ai_hub.core.persistence.access.entities.tenant_metadata_entity import TenantMetadataEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.persistence.rag.datalake.entities import BucketEntity, IngestorType, NamespaceEntity

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.routes.access.default_tenant_access_rules_service import DefaultTenantAccessRulesService
from swiss_ai_hub.api.runners.lifetime.agent_admin_schedule_rule_migration import AgentAdminScheduleRuleMigration
from swiss_ai_hub.api.runners.lifetime.default_role_definition import DefaultRoleDefinition
from swiss_ai_hub.api.runners.lifetime.empty_namespace_scope_migration import EmptyNamespaceScopeMigration
from swiss_ai_hub.api.runners.lifetime.knowledge_root_rule_migration import KnowledgeRootRuleMigration
from swiss_ai_hub.api.runners.lifetime.legacy_organization_memory_tenant_migration import (
    LegacyOrganizationMemoryTenantMigration,
)
from swiss_ai_hub.api.runners.lifetime.llm_request_timeout_migration import LLMRequestTimeoutMigration
from swiss_ai_hub.api.runners.lifetime.oversized_input_limit_migration import OversizedInputLimitMigration
from swiss_ai_hub.api.runners.lifetime.plaintext_agent_secret_migration import PlaintextAgentSecretMigration
from swiss_ai_hub.api.runners.lifetime.pre_pair_knowledge_collection_migration import (
    PrePairKnowledgeCollectionMigration,
)
from swiss_ai_hub.api.runners.lifetime.process_root_rule_migration import ProcessRootRuleMigration
from swiss_ai_hub.api.runners.lifetime.profile_cron_schedule_migration import ProfileCronScheduleMigration
from swiss_ai_hub.api.runners.lifetime.retired_cron_element_migration import RetiredCronElementMigration
from swiss_ai_hub.api.runners.lifetime.stale_role_name_migration import StaleRoleNameMigration

logger = logging.getLogger(__name__)


async def _backfill_existing_users_into_startup_group(tenant_id: str) -> None:
    """One-time backfill: adds all pre-existing realm users to the startup tenant group.

    Keycloak's defaultGroups only affects users created after the group is configured.
    Users that already existed in the realm (e.g. the seeded admin from the realm import)
    need to be added explicitly. Only runs the first time the startup tenant is created —
    never on subsequent startups, so admin-initiated removals are not reverted.
    """
    all_users = await KeycloakAdminService.get_all_users()
    for user in all_users:
        await KeycloakAdminService.assign_user_to_tenant(user.id, tenant_id)
        logger.info(f"Backfilled user '{user.username}' into startup tenant group")


# A changed definition reaches only roles created after the change: seeding never edits a stored role. Roles that
# already exist need a transitional migration of their own, as `KnowledgeRootRuleMigration` is.
_DEFAULT_ROLE_DEFINITIONS: list[DefaultRoleDefinition] = [
    DefaultRoleDefinition(
        name="AIHubUser",
        description="Grants global user access to AI-Hub",
        access_rules=["aihub.user.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubAdmin",
        description="Grants global administrative access to AI-Hub",
        access_rules=["aihub.admin.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubTenantUser",
        description=(
            "Grants chat with the tenant's standard models and its default assistant, the conversation panels, the "
            "user's own files and memories, but no knowledge databases, processes or other assistants until an admin "
            "grants them"
        ),
        # The thread, knowledge, user-knowledge and user-memory services open the panels behind the icons under an
        # assistant's reply in Open WebUI (tracing, sources, my files, memories). Models are named literally as their
        # access-rule tokens: a model a deployment does not serve matches nothing and grants nothing. The tenant's
        # default assistant is added per tenant, as aihub.user.agent.UniversalAgent.<id>, when the tenant is created.
        access_rules=[
            "aihub.user.service.openai",
            "aihub.user.service.file",
            "aihub.user.service.myaccount",
            "aihub.user.service.notification",
            "aihub.user.service.suite",
            "aihub.user.service.event",
            "aihub.user.service.agent",
            "aihub.user.service.thread",
            "aihub.user.service.knowledge",
            "aihub.user.service.userknowledge",
            "aihub.user.service.usermemory",
            "aihub.user.memory.user",
            "aihub.user.model.embedding.bge-m3",
            "aihub.user.model.image-generation.flux",
            "aihub.user.model.reranker.bge",
            "aihub.user.model.text-generation.Kimi-K2_6",
            "aihub.user.model.text-generation.Ministral-3-14B-Instruct-2512",
            "aihub.user.model.text-generation.Qwen3_5-122B-A10B-FP8",
            "aihub.user.model.text-generation.gemma-4-31B-it",
            "aihub.user.model.transcription.whisper-large-v3",
        ],
    ),
    DefaultRoleDefinition(
        name="AIHubAgentUser",
        description="Grants access to all agents but to nothing else",
        access_rules=["aihub.user.agent.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubAgentAdmin",
        description="Grants admin access to all agents and their schedules, but to nothing else",
        access_rules=["aihub.admin.agent.>", "aihub.admin.service.schedule"],
    ),
    DefaultRoleDefinition(
        name="AIHubKnowledgeUser",
        description="Grants access to all knowledge databases but to nothing else",
        access_rules=["aihub.user.knowledge.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubKnowledgeAdmin",
        description="Grants admin access to all knowledge databases but to nothing else",
        # Both forms are needed: ``knowledge.>`` covers every existing database, while the bare
        # ``knowledge`` root is what creating a new one is guarded on — a database that does not exist
        # yet cannot be named by a rule.
        access_rules=["aihub.admin.knowledge", "aihub.admin.knowledge.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubProcessUser",
        description="Grants access to all processes but to nothing else",
        access_rules=["aihub.user.process.>"],
    ),
    DefaultRoleDefinition(
        name="AIHubProcessAdmin",
        description="Grants admin access to all processes but to nothing else",
        access_rules=["aihub.admin.process", "aihub.admin.process.>"],
    ),
]


@no_trace
async def initialize_startup_tenant() -> TenantMetadataEntity | None:
    """
    Initialize the startup tenant for the platform.

    Creates the MongoDB tenant metadata and ensures a matching Keycloak group exists
    under /tenants/<tenant-name>. The Keycloak realm configures this group as a
    default group so all new users are automatically members. Also seeds the
    tenant's default role set (idempotent, gated by ``CREATE_DEFAULT_ROLES``).
    """
    # Before anything is stored: a first boot writes these roles onto the startup tenant for good.
    validate_new_tenant_later_member_roles()
    settings = StartupTenantSettings()

    existing_tenant = TenantMetadataEntity.get_startup_tenant_metadata()
    if existing_tenant:
        logger.info(
            f"Startup tenant '{existing_tenant.name}' (id={existing_tenant.id}) already exists, skipping creation"
        )
        await initialize_default_roles_for_tenant(str(existing_tenant.id))
        return existing_tenant

    # An unset ACCESS_RULES means "whatever this instance considers standard", which can only be answered by
    # reading the live model roster. Only reachable on the very first boot of a new instance — the early
    # return above covers every later start — so an unreachable gateway costs a container restart, not an
    # outage, and naming the rules explicitly opts out of the lookup altogether.
    access_rules = settings.access_rules_list or await DefaultTenantAccessRulesService.derive()
    default_agent_id = None
    default_agent_level = DefaultTenantAgentGrant.ceiling_level(access_rules)
    if default_agent_level != AccessLevel.ACCESS_DENIED:
        default_agent_id = DefaultTenantAgentGrant.new_agent_id()
        access_rules = DefaultTenantAgentGrant.ceiling_with_instance(
            access_rules, default_agent_level, default_agent_id
        )

    tenant = TenantMetadataEntity.ensure_startup_tenant_metadata_exists(
        tenant_id=settings.ID,
        name=settings.NAME,
        description=settings.DESCRIPTION,
        access_rules=access_rules,
        later_member_roles=UserSignupSettings().later_member_roles_for_new_tenant(AIHubSettings().CREATE_DEFAULT_ROLES),
        default_agent_id=default_agent_id,
    )
    logger.info(f"Successfully created startup tenant '{tenant.name}' (id={tenant.id})")

    try:
        await KeycloakAdminService.create_tenant_group(tenant.id)
        logger.info(f"Keycloak tenant group '/tenants/{tenant.id}' created")
        await _backfill_existing_users_into_startup_group(tenant.id)
        await KeycloakAdminService.assign_superuser_to_tenant(tenant.id)
    except KeycloakGetError:
        logger.warning(
            f"Could not sync Keycloak group for tenant '{tenant.name}'"
            " - Keycloak may not have the required permissions yet"
        )

    await initialize_default_roles_for_tenant(str(tenant.id))
    # From the stored row: a replica that stored the startup tenant first chose the id the ceiling names.
    if tenant.default_agent_id:
        DefaultTenantAgentGrant.ensure_role_rule(str(tenant.id), tenant.default_agent_id)
    return tenant


@no_trace
async def initialize_default_roles_for_tenant(tenant_id: str) -> None:
    """
    Seed the default role set for a tenant. Idempotent.

    A role that already exists is left exactly as stored. This runs on every API start and on every provisioning
    push, and a rule missing from a stored role may be one an admin removed on purpose (aihub-core-private#401), so a
    release that changes a definition updates the stored roles with its own transitional migration instead.

    Gated by ``AIHubSettings().CREATE_DEFAULT_ROLES``: when disabled, tenants
    start empty and an admin is expected to create roles manually.
    """
    if not AIHubSettings().CREATE_DEFAULT_ROLES:
        logger.info(f"CREATE_DEFAULT_ROLES disabled; skipping default role seeding for tenant '{tenant_id}'")
        return

    for role_def in _DEFAULT_ROLE_DEFINITIONS:
        if RoleEntity.objects(name=role_def.name, tenant_id=tenant_id).first():
            logger.info(f"Role '{role_def.name}' already exists for tenant '{tenant_id}', skipping creation")
            continue
        try:
            RoleEntity.create_tenant_role(
                name=role_def.name,
                description=role_def.description,
                access_rules=role_def.access_rules,
                tenant_id=tenant_id,
            )
            logger.info(f"Successfully created role '{role_def.name}' for tenant '{tenant_id}'")
        except Exception:
            logger.exception(f"Failed to create role '{role_def.name}' for tenant '{tenant_id}'")
            raise


@no_trace
async def finalize_role_setup(redis: Redis) -> None:
    """Runs post-tenant-initialization role checks and superuser bookkeeping."""
    await _validate_signup_roles()
    await initialize_superuser_token(redis)


async def _validate_signup_roles() -> None:
    """Checks that the roles the startup tenant hands out exist there."""
    settings = UserSignupSettings()
    startup_tenant = TenantMetadataEntity.get_startup_tenant_metadata()
    tenant_id = str(startup_tenant.id) if startup_tenant else ""
    stored = startup_tenant.later_member_roles if startup_tenant else None
    all_configured_roles = set(settings.later_member_roles_for(stored) + settings.first_admin_user_roles_list)

    existing_roles = set(RoleEntity.filter_existing_roles(list(all_configured_roles), tenant_id))
    missing_roles = all_configured_roles - existing_roles
    if missing_roles:
        later_source = (
            "the roles the startup tenant stored for later members when it was created"
            if stored is not None
            else "AIHUB_USER_SIGNUP_REGULAR_USER_ROLES"
        )
        raise RuntimeError(
            f"Configured signup roles do not exist in the startup tenant: {sorted(missing_roles)}. "
            f"Check AIHUB_USER_SIGNUP_FIRST_ADMIN_USER_ROLES and {later_source}."
        )
    logger.info(f"All configured signup roles validated: {sorted(all_configured_roles)}")


def validate_new_tenant_later_member_roles() -> None:
    """A new tenant holds only the seeded default roles, so the roles it stores for later members must be among them.

    sysadmin-api runs it too: it creates tenants from its own environment, which nothing else checks.
    """
    seeded = {definition.name for definition in _DEFAULT_ROLE_DEFINITIONS}
    stored = UserSignupSettings().later_member_roles_for_new_tenant(AIHubSettings().CREATE_DEFAULT_ROLES)
    unseeded = sorted(set(stored or []) - seeded)
    if unseeded:
        raise RuntimeError(
            f"AIHUB_USER_SIGNUP_NEW_TENANT_LATER_MEMBER_ROLES names roles new tenants are not seeded with: {unseeded}"
        )


_SUPERUSER_TOKEN_NAME = "superuser-static-token"
_SUPERUSER_TOKEN_TTL = timedelta(days=365 * 100)


async def initialize_superuser_token(redis: Redis) -> None:
    """
    Ensures the superuser Keycloak user exists with the AIHubSysAdmin realm role,
    then upserts a ``BearerToken`` row holding the static ``SUPERUSER_TOKEN`` env
    var so internal services (OpenWebUI, RAG, images, audio, doc loader, Langfuse
    provisioner) can authenticate against the API as that user via
    ``TokenAuthHandler``.

    Fails loudly if the seeded Keycloak user is missing or lacks the sysadmin
    realm role — the platform cannot function correctly without it.
    """
    settings = SuperuserSettings()

    if SYS_ADMIN_ROLE not in settings.roles_list:
        raise RuntimeError(
            f"SUPERUSER_ROLES_JSON must contain '{SYS_ADMIN_ROLE}' so the seeded superuser has sysadmin access "
            f"(got: {settings.roles_list})."
        )

    try:
        keycloak_user = await KeycloakAdminService.find_user_by_email(settings.EMAIL)
    except KeycloakGetError as e:
        raise RuntimeError(
            f"Could not query Keycloak for superuser (email={settings.EMAIL}): {e}. "
            "Ensure the Keycloak realm import has completed before the API starts."
        ) from e

    if not keycloak_user:
        raise RuntimeError(
            f"Superuser not found in Keycloak (email={settings.EMAIL}). "
            "Ensure the realm import creates a user with this email."
        )

    BearerToken.upsert_static_token(
        name=_SUPERUSER_TOKEN_NAME,
        token_value=settings.TOKEN.get_secret_value(),
        expiry_date=datetime.now(UTC) + _SUPERUSER_TOKEN_TTL,
        user_oid=keycloak_user.id,
    )
    logger.info(f"Superuser bearer token seeded for Keycloak user '{settings.USERNAME}' (id={keycloak_user.id})")

    await KeycloakAdminService.ensure_active_tenant(keycloak_user.id, redis)


@no_trace
async def initialize_knowledge_buckets() -> None:
    """
    Initialize the default knowledge buckets and namespaces.

    Creates the required bucket and namespace entries in MongoDB for the RAG system.
    S3 buckets are created separately by the init-buckets.sh script.
    """
    settings = AIHubSettings()

    if not settings.CREATE_DEFAULT_BUCKETS:
        logger.info("Bucket initialization disabled, skipping")
        return

    buckets_config = [
        {
            "bucket_name": settings.DEFAULT_BUCKET_NAME,
            "namespace": settings.DEFAULT_NAMESPACE_NAME,
            "ingestor": IngestorType.DEFAULT_RAG.value,
        },
        {
            "bucket_name": settings.SHARED_BUCKET_NAME,
            "namespace": settings.SHARED_NAMESPACE_NAME,
            "ingestor": IngestorType.SHARED_RAG.value,
        },
    ]

    for config in buckets_config:
        bucket = await _ensure_bucket_exists(config["bucket_name"], config["ingestor"])
        await _ensure_namespace_exists(bucket, config["namespace"])

    logger.info("Knowledge bucket initialization completed successfully")


@no_trace
async def carry_over_bucket_model_columns() -> None:
    """Reconciles knowledge databases created before ingestors announced their form; see ``BucketEntity``."""
    carried = BucketEntity.carry_over_retired_model_columns()
    if carried:
        logger.info(f"Carried the retired model columns of {carried} knowledge database(s) into their configuration")


# Transitional: asynchronous user-memory storage became the only mode (ADR
# 2026_09_11_async_user_memory_storage_as_the_only_mode), so this flag no longer exists on any blueprint.
# Profiles saved before that keep working without this — a config model ignores keys it does not declare —
# so this only stops the retired key from being stored and echoed back by the edit form. Delete it, and the
# entity method it calls, once deployments have upgraded past it.
_RETIRED_CONFIG_KEYS = ["user_memory.enable_async_memory_storage"]


async def strip_retired_agent_config_keys() -> None:
    """Removes config keys that no blueprint declares any more from the profiles still carrying them."""
    for config_key in _RETIRED_CONFIG_KEYS:
        stripped = await AgentConfigEntityDocument.unset_config_key(config_key)
        if stripped:
            logger.info(f"Stripped the retired '{config_key}' config key from {stripped} agent profile(s)")


# Transitional: since #1603 a retriever must name its namespaces or set `all_namespaces`, and an empty list,
# which used to search everything, aborts every run (#1836). Saves now reject it, so no new one appears; this
# rewrites the ones stored before. Delete it, `EmptyNamespaceScopeMigration` and the entities'
# `replace_config_data_if_unchanged`, once deployments have upgraded past it.
async def widen_empty_retriever_namespace_scopes() -> None:
    """Gives every stored retriever with an empty namespace scope the all-namespaces scope it used to mean."""
    migrated = await EmptyNamespaceScopeMigration.run()
    if migrated:
        logger.info(f"Widened an empty retriever namespace scope to all namespaces in: {', '.join(migrated)}")


# Transitional: mail categories name their collections as (database, collection) pairs, and the old keys left in a
# profile narrowed a category back to its old collection after an admin switched the selection off
# (aihub-core-private#299). Delete it and `PrePairKnowledgeCollectionMigration` once deployments have upgraded past it.
async def carry_over_pre_pair_knowledge_collections() -> None:
    """Rewrites mail categories still in the pre-pair collection shape, and removes the old keys from every profile."""
    migrated = await PrePairKnowledgeCollectionMigration.run()
    if migrated:
        logger.info(f"Carried pre-pair knowledge collections over to pairs in: {', '.join(migrated)}")


# Transitional: the LLM request timeout default dropped from 600 s to 300 s (aihub-core-private#349), and the edit form
# stores the default it showed, so profiles saved before keep 600 s until rewritten. Delete it and
# `LLMRequestTimeoutMigration` once deployments have upgraded past it.
async def lower_llm_request_timeouts() -> None:
    """Rewrites every stored LLM request timeout still at the old 600 s default to the new 300 s one."""
    migrated = await LLMRequestTimeoutMigration.run()
    if migrated:
        logger.info(f"Lowered the LLM request timeout from 600 s to 300 s in: {', '.join(migrated)}")


# Transitional: organization memory was read and edited through one owner shared by every tenant. Delete these two
# functions and `LegacyOrganizationMemoryTenantMigration` once deployments have upgraded past it.
async def retarget_legacy_organization_memory_profiles() -> None:
    """Points every profile still scoped to the shared organization-memory owner at the startup tenant."""
    migrated = await LegacyOrganizationMemoryTenantMigration(StartupTenantSettings().ID).retarget_profiles()
    if migrated:
        logger.info(f"Moved the organization-memory scope to the startup tenant in: {', '.join(migrated)}")


async def adopt_legacy_organization_memories() -> None:
    """Hands every organization memory stored under the shared owner to the startup tenant."""
    migration = LegacyOrganizationMemoryTenantMigration(StartupTenantSettings().ID)
    adopted = await migration.adopt_memories(ApiLocaleHandler())
    if adopted:
        logger.info(f"Moved {adopted} shared organization memories to the startup tenant")


# Transitional: the input-token limit was pre-filled with 128,000 for every model, and saves are now rejected above 85%
# of the model's window, so such a profile on a smaller model could not be saved at all. Unset, the limit fills that
# share, which is what it ran at already. Delete it and `OversizedInputLimitMigration` once deployments have upgraded
# past it.
async def unset_oversized_input_limits() -> None:
    """Unsets every agent profile's input-token limit that lies above what its model allows."""
    migrated = await OversizedInputLimitMigration.run()
    if migrated:
        logger.info(f"Unset an input-token limit above what the model allows in: {', '.join(migrated)}")


# Transitional: agent-config secrets are stored encrypted since #1587, and saves encrypt them, so no new plaintext
# appears; this encrypts the ones stored before. Delete it and `PlaintextAgentSecretMigration` once deployments have
# upgraded past it. The startup key guard in `lifetime_manager` is not part of this and stays.
async def encrypt_plaintext_agent_secrets() -> None:
    """Encrypts every agent profile's secret still stored in plaintext."""
    migrated = await PlaintextAgentSecretMigration.run()
    if migrated:
        logger.info(f"Encrypted plaintext secrets in: {', '.join(migrated)}")


# Transitional: creating a process instance is now guarded on the bare `aihub.admin.process` root, which the
# `aihub.admin.process.>` wildcard that tenants and roles used to receive does not match. Delete it and
# `ProcessRootRuleMigration` once deployments have upgraded past it.
def add_process_root_rule() -> None:
    """Adds the process root rule to every tenant ceiling and role that holds only the process wildcard."""
    migrated = ProcessRootRuleMigration.run()
    if migrated:
        logger.info(f"Added the process root rule next to the process wildcard in: {', '.join(migrated)}")


# Transitional: creating a knowledge database is guarded on the bare `aihub.admin.knowledge` root, which
# `AIHubKnowledgeAdmin` roles seeded before v0.321.0 lack. This replaces the per-start reconcile that re-added every
# default rule an admin had removed (aihub-core-private#401). It still puts the root back on a role that was seeded
# before v0.321.0 and then had only the root removed, so delete it and `KnowledgeRootRuleMigration` one release after
# it ships.
def add_knowledge_root_rule() -> None:
    """Adds the knowledge root rule to every knowledge admin role still exactly as seeded before v0.321.0."""
    migrated = KnowledgeRootRuleMigration.run()
    if migrated:
        logger.info(f"Added the knowledge root rule next to the knowledge wildcard in: {', '.join(migrated)}")


# Transitional: the Schedules page (#2655) is guarded on `aihub.admin.service.schedule`, which `AIHubAgentAdmin` roles
# seeded before it lack. Delete it and `AgentAdminScheduleRuleMigration` one release after it ships.
def add_agent_admin_schedule_rule() -> None:
    """Adds the schedule rule to every agent admin role still exactly as seeded before #2655."""
    migrated = AgentAdminScheduleRuleMigration.run()
    if migrated:
        logger.info(f"Added the schedule rule to the agent admin role in: {', '.join(migrated)}")


# Transitional: the `cronInput` form element is gone (#2655), and a class form stored before still lists it, which makes
# every read of that form raise. Runs right after the Mongo connection, before the first read of stored forms. Delete it
# and `RetiredCronElementMigration` once deployments have upgraded past it.
async def remove_retired_cron_form_elements() -> None:
    """Strips the retired `cronInput` element from every stored agent class form."""
    changed = await RetiredCronElementMigration.run()
    if changed:
        logger.info(f"Removed the retired cron form element from {changed} agent class form(s)")


_RENAMED_SCHEDULER_SETTINGS = {
    "SCHEDULER_MAX_RUNS_PER_PROFILE_PER_MONTH": "SCHEDULER_MAX_RUNS_PER_SCHEDULE_PER_MONTH",
}


# Transitional: the per-profile run ceiling became a per-schedule one (#2655) and kept no alias. Settings ignore unknown
# variables, so a deployment still setting the old name would lose its ceiling without a word. Delete it once
# deployments have upgraded past it.
def warn_about_renamed_scheduler_settings() -> None:
    """Logs a warning for every renamed scheduler variable still set under its old name."""
    for old_name, new_name in _RENAMED_SCHEDULER_SETTINGS.items():
        if old_name in os.environ:
            logger.warning(
                f"{old_name} is set but no longer read: it was renamed to {new_name}, which is what now limits each "
                f"schedule. Rename it in this deployment's configuration, or the ceiling it set does not apply."
            )


# Transitional: a profile's schedule moved from its `cron` field into a schedule record of its own (#2655). Runs before
# the scheduler starts. Delete it and `ProfileCronScheduleMigration` once deployments have upgraded past it.
async def move_profile_crons_to_schedules() -> None:
    """Moves each profile's `cron` into a system schedule in the profile's tenant, then drops the key.

    The startup tenant takes the schedules of profiles whose tenant cannot be told.
    """
    migrated = await ProfileCronScheduleMigration(StartupTenantSettings().ID).run()
    if migrated:
        logger.info(f"Moved the profile schedule into a system schedule for: {', '.join(migrated)}")


# Transitional: deleting a role now removes its name from every user, but names left by deletions before that would
# re-grant a role created later under the same name to every former holder (aihub-core-private#488). Delete it and
# `StaleRoleNameMigration` once deployments have upgraded past it.
def remove_stale_role_names() -> None:
    """Removes from every user the role names that no longer match a role in their tenant."""
    migrated = StaleRoleNameMigration.run()
    if migrated:
        logger.info(f"Removed role names without a matching role from: {'; '.join(migrated)}")


async def _ensure_bucket_exists(bucket_name: str, ingestor: str) -> BucketEntity:
    """Ensure a bucket exists in the database with the correct ingestor, creating it if necessary.

    The ``ingestor`` is re-asserted on existing rows so the two seeded buckets are labelled with the legacy
    pipeline that owns them. This is labelling, not a safety net: rows predating the field read the inert
    ``unassigned`` default, so no pipeline claims them even if this seeder never runs (e.g. when
    ``CREATE_DEFAULT_BUCKETS`` is off).
    """
    try:
        bucket = BucketEntity.get_bucket_by_bucket_name(bucket_name)
        if bucket.ingestor != ingestor:
            bucket = BucketEntity.update_bucket(str(bucket.id), ingestor=ingestor)
            logger.info(f"Updated bucket '{bucket_name}' ingestor to '{ingestor}'")
        else:
            logger.info(f"Bucket '{bucket_name}' already exists, skipping creation")
        return bucket
    except DoesNotExist:
        try:
            bucket = BucketEntity.create_bucket(bucket_name=bucket_name, db_name=bucket_name, ingestor=ingestor)
            logger.info(f"Successfully created bucket '{bucket_name}'")
            return bucket
        except Exception:
            logger.exception(f"Failed to create bucket '{bucket_name}'")
            raise


async def _ensure_namespace_exists(bucket: BucketEntity, namespace_name: str) -> NamespaceEntity:
    """Ensure a namespace exists for the given bucket, creating it if necessary."""
    bucket_id = str(bucket.id)
    try:
        namespace = NamespaceEntity.get_namespace_by_bucket_and_name(bucket_id=bucket_id, namespace_name=namespace_name)
        logger.info(f"Namespace '{namespace_name}' already exists in bucket '{bucket.bucket_name}', skipping creation")
        return namespace
    except DoesNotExist:
        try:
            namespace = NamespaceEntity.create_namespace(
                bucket_id=bucket_id,
                namespace_name=namespace_name,
                folder_name=namespace_name,
            )
            logger.info(f"Successfully created namespace '{namespace_name}' in bucket '{bucket.bucket_name}'")
            return namespace
        except Exception:
            logger.exception(f"Failed to create namespace '{namespace_name}' in bucket '{bucket.bucket_name}'")
            raise
