import asyncio
from typing import Any

from pydantic import TypeAdapter
from swiss_ai_hub.core.auth import AccessChecker, KeycloakAdminService, UserIdentity
from swiss_ai_hub.core.form import ALL_FORM_OPTIONS, ConfigAuthorizationViolation, FormkitElement, Group, Repeater
from swiss_ai_hub.core.generative_ai import KnowledgeCollectionLabel
from swiss_ai_hub.core.i18n import LocaleHandler

from swiss_ai_hub.api.util.access_refusal import AccessRefusal


class ConfigAuthorizationService:
    """Validates that config values reference only resources the user is authorized to access."""

    _form_elements_adapter = TypeAdapter(list[ALL_FORM_OPTIONS])

    @staticmethod
    async def validate_for_user_or_raise(
        form_elements: list[dict],
        config: dict[str, Any],
        user: UserIdentity,
        t: LocaleHandler,
    ) -> None:
        accessible_tenant_ids = await KeycloakAdminService.get_user_tenant_ids(user.id)

        # A refusal names knowledge through synchronous entity lookups, so the check runs off the event loop.
        await asyncio.to_thread(
            ConfigAuthorizationService.validate_config_authorization_or_raise,
            form_elements=form_elements,
            config=config,
            access_checker=AccessChecker.from_user(user),
            accessible_tenant_ids=accessible_tenant_ids,
            t=t,
        )

    @staticmethod
    def validate_config_authorization_or_raise(
        form_elements: list[dict],
        config: dict[str, Any],
        access_checker: AccessChecker,
        accessible_tenant_ids: set[str],
        t: LocaleHandler,
    ) -> None:
        """Raise a 403 naming every refused resource, if the config references any."""

        typed_elements = ConfigAuthorizationService._form_elements_adapter.validate_python(form_elements)
        violations = ConfigAuthorizationService._validate_elements(
            typed_elements, config, access_checker, accessible_tenant_ids, t, prefix=""
        )
        if violations:
            named = [ConfigAuthorizationService._named_for_users(violation, t) for violation in violations]
            raise AccessRefusal(
                message=t("lib.common.authorization.config_unauthorized"),
                items=list(dict.fromkeys(item for item, _ in named)),
                hint=t("api.common.access_refused.config_hint"),
                violations=[violation for _, violation in named],
            ).as_http_exception()

    @staticmethod
    def _named_for_users(
        violation: ConfigAuthorizationViolation, t: LocaleHandler
    ) -> tuple[str, ConfigAuthorizationViolation]:
        """Form elements name knowledge by its identifiers; the admin reading the refusal knows it by display name.

        Returns the refused resource as the refusal lists it, and the violation with its message in those names. Done
        here rather than in the elements, which cannot reach the knowledge entities without an import cycle.
        """
        match violation.resource_type:
            case "knowledge_namespace":
                database_id, _, namespace_id = violation.resource.partition("/")
                database = KnowledgeCollectionLabel.database_name(database_id, t.locale)
                namespace = KnowledgeCollectionLabel.collection_name(database_id, namespace_id, t.locale)
                item = t("api.common.access_refused.knowledge_collection", database=database, collection=namespace)
                message = t(
                    "lib.common.authorization.no_access_knowledge_namespace", database=database, namespace=namespace
                )
            case "knowledge_database":
                name = KnowledgeCollectionLabel.database_name(violation.resource, t.locale)
                item = t("api.common.access_refused.whole_knowledge_database", name=name)
                message = t("lib.common.authorization.no_access_whole_knowledge_database", name=name)
            case _:
                return violation.resource, violation
        return item, violation.model_copy(update={"message": message})

    @staticmethod
    def _validate_elements(
        elements: list[FormkitElement],
        config: dict[str, Any],
        access_checker: AccessChecker,
        accessible_tenant_ids: set[str],
        t: LocaleHandler,
        prefix: str,
    ) -> list[ConfigAuthorizationViolation]:
        """Walk typed form elements and validate authorization for each."""
        violations: list[ConfigAuthorizationViolation] = []

        for element in elements:
            name = getattr(element, "name", None)
            if not name:
                continue

            field_path = f"{prefix}{name}" if prefix else name

            if isinstance(element, Group):
                nested_config = config.get(name)
                violations.extend(
                    element.validate_authorization(field_path, nested_config, access_checker, accessible_tenant_ids, t)
                )
                if isinstance(nested_config, dict):
                    violations.extend(
                        ConfigAuthorizationService._validate_elements(
                            element.children,
                            nested_config,
                            access_checker,
                            accessible_tenant_ids,
                            t,
                            prefix=f"{field_path}.",
                        )
                    )

            elif isinstance(element, Repeater):
                items = config.get(name)
                if isinstance(items, list):
                    for i, item in enumerate(items):
                        if isinstance(item, dict):
                            violations.extend(
                                ConfigAuthorizationService._validate_elements(
                                    element.children,
                                    item,
                                    access_checker,
                                    accessible_tenant_ids,
                                    t,
                                    prefix=f"{field_path}.{i}.",
                                )
                            )

            else:
                value = config.get(name)
                if value is not None:
                    violations.extend(
                        element.validate_authorization(field_path, value, access_checker, accessible_tenant_ids, t)
                    )

        return violations
