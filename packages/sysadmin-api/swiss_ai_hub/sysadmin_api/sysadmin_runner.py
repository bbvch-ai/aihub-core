import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Self

from fastapi import FastAPI
from mongoengine import connect, disconnect
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Mount
from swiss_ai_hub.api.i18n.middleware.i18n_middleware import I18nMiddleware
from swiss_ai_hub.api.runners.lifetime.initialize_db import validate_new_tenant_later_member_roles
from swiss_ai_hub.core.infrastructure import AIHubSettings, MongoSettings, NatsSettings, RedisSettings, create_s3_client
from swiss_ai_hub.core.infrastructure.openwebui.openwebui_provisioner import OpenWebuiProvisioner
from swiss_ai_hub.core.persistence.access.access_change_hook import AccessChangeHook
from swiss_ai_hub.core.routes import Controller
from swiss_ai_hub.core.runners import OpenApiSchemaService

logger = logging.getLogger(__name__)


class SysadminApiRunner:
    """Standalone runner for the sysadmin plane.

    Deliberately does NOT inherit ``swiss_ai_hub.api.ApiRunner``. The main API's
    runner builds an MCP server and wires a lifespan that connects Milvus, S3,
    WebSocket plumbing, discovery services and provisioners; inheriting it forced a fragile
    "lite vs full lifespan" override.

    This runner builds a plain FastAPI app mounted under ``/api/v1`` with a
    deliberately medium-sized lifespan: **MongoDB + NATS + Redis + S3**. That set is
    enough to mount any ``packages/api`` controller that doesn't depend on
    Milvus / WebSocket / discovery (currently: ``UserController``,
    ``RoleController``, ``MyAccountController.get_my_identity``,
    ``MyTenantController.get_my_tenants``, ``AuthProviderController``, ``OpenWebuiModController``).
    S3 stores uploaded mod archives.
    NATS isn't actively used by the mounted
    controllers' code paths today — it's wired because ``use_nats`` is a
    declared dependency on a handful of endpoints (e.g. ``UserController.get_user``)
    and FastAPI resolves dependencies eagerly. ``I18nMiddleware`` is wired so
    ``use_locale`` resolves cleanly for the same reason.

    Adding more infra (Milvus, WebSocket, discovery) here is fine
    when a future mounted controller needs it — match the source pattern in
    ``packages/api/.../lifetime_manager.py`` and extend the closure below.
    """

    def __init__(
        self,
        *,
        title: str = "Swiss AI Hub Sysadmin API",
        description: str = "System administration plane.",
        api_path: str = "/api/v1",
        origins: list[str] | None = None,
    ):
        self.api_path = api_path
        self.controllers: set[Controller] = set()
        self._api_app = FastAPI(
            title=title,
            description=description,
            version=AIHubSettings().VERSION,
            debug=AIHubSettings().API_DEBUG_MODE,
            redirect_slashes=True,
            # Match ApiRunner: operation_id == route name so the generated SDK uses
            # readable method names.
            generate_unique_id_function=OpenApiSchemaService.operation_id_from_route_name,
        )

        cors_origins = list(origins or [])
        if AIHubSettings().FRONTEND_ORIGIN:
            cors_origins += [item.strip() for item in AIHubSettings().FRONTEND_ORIGIN.split(",")]
        self._api_app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        # I18nMiddleware sets ``request.state.locale`` so ``use_locale`` resolves
        # for endpoints that declare it (currently dormant on sysadmin-api, but
        # any mounted ``packages/api`` controller using ``use_locale`` works).
        self._api_app.add_middleware(I18nMiddleware)

        # Match ApiRunner: tenant-scoped controllers mounted here keep their
        # ``/{tenant_id}/...`` URL prefix from ``TenantScopedController``. FastAPI
        # only documents params declared on the endpoint function, not ones that
        # come from the router prefix, so without this post-processor the
        # generated SDK on sysadmin-web is missing ``tenant_id`` from every
        # tenant-scoped path type.
        original_openapi = self._api_app.openapi

        def custom_openapi() -> dict:
            if self._api_app.openapi_schema:
                return self._api_app.openapi_schema
            schema = original_openapi()
            self._api_app.openapi_schema = OpenApiSchemaService.inject_tenant_id_into_openapi(schema)
            return self._api_app.openapi_schema

        self._api_app.openapi = custom_openapi  # type: ignore[method-assign]

    @property
    def platform_api_base_url(self) -> str | None:
        """The sysadmin plane mounts only a curated controller subset, so endpoints whose catalog
        depends on the *deployed* surface (the access-capability table) must defer to the main API,
        which authoritatively knows what it serves. Predictable per deployment — ``http://api:8000``
        in compose, ``http://localhost:8000`` in local dev (``AIHUB_INTERNAL_API_BASE_URL``).
        """
        return AIHubSettings().INTERNAL_API_BASE_URL

    def mount(self, *controllers: Controller) -> Self:
        for controller in controllers:
            controller.mount(self._api_app, self)
            self.controllers.add(controller)
        return self

    def create_app(self) -> Starlette:
        api_app = self._api_app

        @asynccontextmanager
        async def lifespan(_: Starlette) -> AsyncGenerator:
            """MongoDB + NATS + Redis + S3 lifespan for sysadmin-api.

            The closure captures ``api_app`` so resources land on the inner
            FastAPI app's ``state`` — that's the app FastAPI dependencies
            (``use_nats``, ``use_redis``) reach via ``request.app.state``.
            """
            print(AIHubSettings().startup_banner)
            # Every tenant created here stores these roles for good, so a wrong name must stop the start.
            validate_new_tenant_later_member_roles()
            logger.info("Sysadmin API starting: MongoDB + NATS + Redis + S3")
            connect(
                db=AIHubSettings().MONGO_MAIN_DB_NAME,
                host=MongoSettings().CONNECTION_STRING.get_secret_value(),
                uuidRepresentation="standard",
            )
            redis = RedisSettings.create_client()
            nc = await NatsSettings.create_client()
            api_app.state.nc = nc
            api_app.state.redis = redis

            # MongoEngine signals are per-process — mutations through sysadmin-api
            # need their own listener to mirror access changes to OpenWebUI.
            AccessChangeHook.connect(OpenWebuiProvisioner(redis=redis))

            try:
                api_app.state.s3_client = await run_in_threadpool(create_s3_client)
                yield
            finally:
                logger.info("Sysadmin API shutting down")
                if hasattr(api_app.state, "s3_client"):
                    await run_in_threadpool(api_app.state.s3_client.close)
                await nc.drain()
                await redis.close()
                disconnect()

        return Starlette(
            routes=[Mount(self.api_path, app=api_app)],
            lifespan=lifespan,
        )
