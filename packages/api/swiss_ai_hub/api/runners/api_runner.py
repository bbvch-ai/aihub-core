import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Self, override

from fastapi import FastAPI
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType, RouteMap
from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware
from starlette.routing import Mount
from swiss_ai_hub.core.infrastructure import AIHubSettings, FastApiInstrumentationService
from swiss_ai_hub.core.routes import Controller
from swiss_ai_hub.core.runners import OpenApiSchemaService, Runner

from swiss_ai_hub.api.i18n.api_locale_handler import ApiLocaleHandler
from swiss_ai_hub.api.i18n.middleware.i18n_middleware import I18nMiddleware
from swiss_ai_hub.api.request_limits.api_request_limit_settings import ApiRequestLimitSettings
from swiss_ai_hub.api.request_limits.body_size_limit_middleware import BodySizeLimitMiddleware
from swiss_ai_hub.api.routes.agent.agent_controller import AgentController
from swiss_ai_hub.api.routes.openai.openai_error_handler import OpenaiErrorHandler
from swiss_ai_hub.api.routes.parsing.parsing_controller import ParsingController
from swiss_ai_hub.api.routes.process.process_controller import ProcessController
from swiss_ai_hub.api.routes.user_knowledge.user_knowledge_controller import UserKnowledgeController
from swiss_ai_hub.api.runners.lifetime.lifetime_manager import lifetime_manager

logger = logging.getLogger(__name__)

# zlib's own default: Starlette's 9 takes about twice the CPU on listing-sized JSON for output barely 1% smaller.
GZIP_COMPRESS_LEVEL = 6
# File downloads go out as octet-stream whatever they hold, mostly PDFs and Office files that are compressed already:
# gzip spent half a second of CPU on 20 MB of such bytes and sent them back slightly larger.
GZIP_EXCLUDED_CONTENT_TYPES = (*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/octet-stream")


class ApiRunner(Runner):
    """
    A concrete implementation of Runner for standard API services with
    internationalization and CORS support.

    ### Why Use ApiRunner?
    `ApiRunner` extends the base `Runner` class with specific features for standard HTTP APIs:
    - Configures CORS middleware with sensible defaults
    - Integrates internationalization (i18n) for API responses
    - Applies tag-based OpenAPI documentation organization
    - Provides a lifecycle manager tailored for API services

    ### Key Features
    - **CORS Configuration:** Automatically configures Cross-Origin Resource Sharing with
      appropriate origins from configuration.
    - **Internationalization:** Integrates with `I18nMiddleware` for multilingual support.
    - **Enhanced Documentation:** Generates OpenAPI tags and descriptions from controllers.
    - **Lifecycle Management:** Uses the API-specific lifetime manager.

    ### Usage
    ```python
    runner = ApiRunner(api_path="/api/v1", title="My API")
    runner.mount(UserController(), ProductController())  # Mount controllers
    app = runner.create_app()  # Get the FastAPI instance
    ```

    Run the resulting `app` using `uvicorn` or another ASGI server.
    """

    def __init__(
        self,
        api_path: str = "/api/v1",
        title: str = "AI Hub",
        description: str = "AI Hub Backend",
        origins: list[str] | None = None,
    ):
        super().__init__(api_path, title, description, origins)

    @property
    def lifetime_manager(self) -> Callable[[FastAPI], AbstractAsyncContextManager]:
        return lifetime_manager

    @override
    def create_app(self) -> Starlette:
        mcp = FastMCP.from_fastapi(
            app=self._api_app,
            route_maps=[
                RouteMap(methods=["GET"], pattern=r".*\{.*\}.*", mcp_type=MCPType.RESOURCE_TEMPLATE),
                RouteMap(methods=["GET"], pattern=r".*", mcp_type=MCPType.RESOURCE),
                RouteMap(methods=["POST"], pattern=r".*", mcp_type=MCPType.EXCLUDE),
                RouteMap(methods=["PUT"], pattern=r".*", mcp_type=MCPType.EXCLUDE),
                RouteMap(methods=["PATCH"], pattern=r".*", mcp_type=MCPType.EXCLUDE),
                RouteMap(methods=["DELETE"], pattern=r".*", mcp_type=MCPType.EXCLUDE),
            ],
        )
        mcp_app = mcp.http_app(path="/")

        @asynccontextmanager
        async def combined_lifespan(app):
            # Start API lifespan first
            api_lifespan = self.lifetime_manager(self._api_app)

            async with api_lifespan:
                # Then start MCP lifespan
                mcp_lifespan = mcp_app.lifespan(mcp_app)
                async with mcp_lifespan:
                    yield

        app = Starlette(
            routes=[
                Mount(self.api_path, app=self._api_app),
                Mount("/mcp", app=mcp_app),
            ],
            lifespan=combined_lifespan,
        )

        app.state.api_app = self._api_app
        for controller in self.controllers:
            if isinstance(controller, AgentController):
                app.state.agent_controller = controller

            if isinstance(controller, ProcessController):
                app.state.process_controller = controller

        self._api_app.state = app.state
        mcp_app.state = app.state

        FastApiInstrumentationService.instrument(self._api_app)

        return app

    def _get_api_app(self) -> FastAPI:
        """
        Creates the API FastAPI application that will be mounted under `api_path`.
        Applies middleware like CORS and i18n. The controllers are mounted onto this app.
        """
        app = super()._get_api_app()

        # Custom OpenAPI schema hook to inject tenant_id path parameter
        original_openapi = app.openapi

        def custom_openapi():
            if app.openapi_schema:
                return app.openapi_schema
            schema = original_openapi()
            app.openapi_schema = OpenApiSchemaService.inject_tenant_id_into_openapi(schema)
            return app.openapi_schema

        app.openapi = custom_openapi  # type: ignore[method-assign]

        # Added first so it runs innermost: CORS still wraps its 413, which a browser could not read otherwise.
        limits = ApiRequestLimitSettings()
        app.add_middleware(
            BodySizeLimitMiddleware,
            max_bytes=limits.MAX_BODY_BYTES,
            exempt_path_suffixes=(ParsingController.STREAMED_UPLOAD_PATH,),
            form_upload_limits={UserKnowledgeController.UPLOAD_PATH: limits.my_files_max_upload_bytes},
        )

        # Listings such as `/agents/instances` repeat class-level schemas per profile and reach megabytes. Inside
        # `I18nMiddleware`, whose `BaseHTTPMiddleware` re-sends every response as a stream: out there, gzip would take
        # each one for a stream, compress even the smallest and drop its Content-Length. SSE and audio streams are
        # excluded by default; any other stream is flushed chunk by chunk.
        app.add_middleware(
            GZipMiddleware, compresslevel=GZIP_COMPRESS_LEVEL, exclude_content_types=GZIP_EXCLUDED_CONTENT_TYPES
        )

        origins = self.origins or ["http://localhost:8080"]
        if AIHubSettings().FRONTEND_ORIGIN:
            origins += [item.strip() for item in AIHubSettings().FRONTEND_ORIGIN.split(",")]

        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_origin_regex=r"https://.*\.ai-agents\.ch",
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

        # Internationalization middleware
        app.add_middleware(I18nMiddleware)
        OpenaiErrorHandler.register(app)
        return app

    def mount(self, *controllers: Controller) -> Self:
        """
        Mounts one or more controllers onto the API application.

        Controllers extending ``TenantScopedController`` are mounted under
        ``/{tenant_id}/<route>``. Global controllers (``Controller``, including
        ``HealthController``) are mounted at their base route without a tenant prefix.
        """
        super().mount(*controllers)

        existing_tag_names = {tag["name"] for tag in (self._api_app.openapi_tags or [])}
        new_tags = [
            {
                "name": ApiLocaleHandler().extract(controller.name, locale="en"),
                "description": ApiLocaleHandler().extract(controller.description, locale="en"),
            }
            for controller in controllers
        ]
        self._api_app.openapi_tags = (self._api_app.openapi_tags or []) + [
            tag for tag in new_tags if tag["name"] not in existing_tag_names
        ]

        # Pre-populate state with controller references so they're available
        # before create_app() is called (needed for SimulatedAgentApiTestRunner)
        for controller in controllers:
            if isinstance(controller, AgentController):
                self._api_app.state.agent_controller = controller
            if isinstance(controller, ProcessController):
                self._api_app.state.process_controller = controller

        return self
