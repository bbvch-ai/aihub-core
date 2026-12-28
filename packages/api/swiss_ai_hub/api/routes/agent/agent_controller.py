import asyncio
from functools import partial
from typing import Annotated, Self

from fastapi import BackgroundTasks, Depends, HTTPException, Path, Query, Response, Security
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.events.agent import StoredImage
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.persistence.agents import AgentClassEntity
from swiss_ai_hub.core.persistence.agents.agent_config_entity_document import AgentConfigEntityDocument
from swiss_ai_hub.core.routes import TenantScopedController

from swiss_ai_hub.api.decorators.access_catalog import access_catalog_entry
from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.i18n.dependencies.use_locale import use_locale
from swiss_ai_hub.api.pagination.type.page_number import PageNumber
from swiss_ai_hub.api.pagination.type.page_size import PageSize
from swiss_ai_hub.api.routes.agent.agent_file_upload_service import AgentFileUploadService
from swiss_ai_hub.api.routes.agent.agent_service import AgentService
from swiss_ai_hub.api.routes.agent.dependencies.use_agent_file_upload import use_agent_file_upload_service
from swiss_ai_hub.api.routes.agent.dto.agent_class_dto import AgentClassDTO
from swiss_ai_hub.api.routes.agent.dto.agent_file_batch_validation_request import AgentFileBatchValidationRequest
from swiss_ai_hub.api.routes.agent.dto.agent_file_batch_validation_response import AgentFileBatchValidationResponse
from swiss_ai_hub.api.routes.agent.dto.agent_file_upload_request import AgentFileUploadRequest
from swiss_ai_hub.api.routes.agent.dto.agent_file_upload_response import AgentFileUploadResponse
from swiss_ai_hub.api.routes.agent.dto.agent_instance_list_item_dto import AgentInstanceListItemDTO
from swiss_ai_hub.api.routes.agent.dto.create_agent_instance_request import CreateAgentInstanceRequest
from swiss_ai_hub.api.routes.agent.dto.full_agent_instance_dto import FullAgentInstanceDTO
from swiss_ai_hub.api.routes.agent.dto.paginated_agent_instances_response import PaginatedAgentInstancesResponse
from swiss_ai_hub.api.routes.agent.dto.update_agent_instance_dto import UpdateAgentInstanceDTO
from swiss_ai_hub.api.routes.thread.dto.paginated_threads_response import PaginatedThreadsResponse
from swiss_ai_hub.api.routes.user_knowledge.user_knowledge_service import UserKnowledgeService


class AgentController(TenantScopedController):
    """
    A controller managing endpoints related to agents, including classes and instances.

    ### API Structure
    - Agent Classes: `/agents/classes` - Agent definitions/templates
    - Agent Instances: `/agents/classes/{agent_class}/instances` - Configured deployments
    - Cross-class instances: `/agents/instances` - All instances across classes
    """

    name = ApiLocaleString.from_i18n_path("api.controllers.agent.name")
    description = ApiLocaleString.from_i18n_path("api.controllers.agent.description")
    icon = "mage:robot"

    # Generalises this controller's own admin guards below (`aihub.admin.agent.{agent_class}[.{agent_id}]`):
    # the app is a management surface, while `aihub.user.service.agent` is held by everyone who merely chats.
    suite_visibility_permission = f"{AccessChecker.ADMIN_PREFIX}agent.?>"

    not_authorized_to_view_exception = HTTPException(status_code=403, detail="Not authorized to view this resource")

    _AGENT_INSTANCE_ROUTE = "/classes/{agent_class}/instances/{agent_id}"

    def __init__(
        self, *, auth: AuthHandler, route: str = "/agents", additionally_required_permission: str | None = None
    ):
        super().__init__(auth=auth, route=route, additionally_required_permission=additionally_required_permission)

    # ==================== Agent Classes Endpoints ====================

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.agent.see")
    def get_agent_classes(self, route: str = "/classes") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_agent_classes(
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.agent.?>"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            online: Annotated[bool | None, Query(description="Filter by online status")] = None,
        ) -> list[AgentClassDTO]:
            """
            Retrieve the agent classes this caller may reach.
            Use `?online=true` for online classes only, `?online=false` for offline only.
            """
            agent_classes = await AgentService.get_agent_classes(t, online=online)
            # Filtered per class because the route guard is an existence query that any single agent rule
            # satisfies, so without this a tenant curated down to a subset still sees every blueprint and
            # learns of the block only on click-through.
            access_checker = AccessChecker.from_user(user)
            return [
                agent_class
                for agent_class in agent_classes
                if access_checker.has_access_to_agent_class(agent_class.agent_class)
            ]

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.agent.see_class")
    def get_agent_class(self, route: str = "/classes/{agent_class}") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_agent_class(
            agent_class: str,
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.agent.{agent_class}.?>"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> AgentClassDTO:
            """
            Retrieve details for a specific agent class.
            """
            return await AgentService.get_agent_class(agent_class, t)

        return self

    def get_agent_class_instances(self, route: str = "/classes/{agent_class}/instances") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_agent_class_instances(
            agent_class: str,
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.agent.{agent_class}.?>"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[AgentInstanceListItemDTO]:
            """
            Retrieve the instances of a specific agent class the caller may see, ordered by name and ID.
            Items carry what a list shows; the single-instance endpoint returns the full instance.
            """
            return await AgentService.get_agent_class_instances(agent_class, t, AccessChecker.from_user(user))

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.agent.create")
    def create_agent_instance(self, route: str = "/classes/{agent_class}/instances") -> Self:
        from fastapi import status

        @self.router.post(route, tags=self.tags, status_code=status.HTTP_201_CREATED)
        async def create_agent_instance(
            agent_class: str,
            request: CreateAgentInstanceRequest,
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.agent.{agent_class}"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> FullAgentInstanceDTO:
            """
            Create a new agent instance from an existing agent class.
            """
            return await AgentService.create_agent_instance(agent_class, request, t, user=user)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.agent.use")
    def get_agent_instance(self, route: str = _AGENT_INSTANCE_ROUTE) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_agent_instance(
            agent_class: str,
            agent_id: str,
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.agent.{agent_class}.{agent_id}"))
            ],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> FullAgentInstanceDTO:
            """
            Retrieve details for a specific agent instance, including its configuration.
            """
            return await AgentService.get_agent_instance(agent_class, agent_id, t)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.agent.manage")
    def update_agent_instance(self, route: str = _AGENT_INSTANCE_ROUTE) -> Self:
        @self.router.put(route, tags=self.tags)
        async def update_agent_instance(
            agent_class: str,
            agent_id: str,
            request: UpdateAgentInstanceDTO,
            user: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.agent.{agent_class}.{agent_id}"))
            ],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> FullAgentInstanceDTO:
            """
            Update the configuration for a specific agent instance.
            """
            await AgentService.update_agent_instance(agent_class, agent_id, request.configuration, t, user=user)

            class_entity = await AgentClassEntity.get_by_agent_class(agent_class)
            config_entity = await AgentConfigEntityDocument.find_for_class_and_id(agent_class, agent_id)

            if not class_entity or not config_entity:
                raise HTTPException(status_code=404, detail=f"Agent instance {agent_class}/{agent_id} not found.")

            is_online = class_entity.is_online_since(await AgentClassEntity.online_threshold())
            return FullAgentInstanceDTO.from_class_and_config(class_entity, config_entity, t, is_online=is_online)

        return self

    def delete_agent_instance(self, route: str = _AGENT_INSTANCE_ROUTE) -> Self:
        from fastapi import Response, status

        @self.router.delete(route, tags=self.tags, status_code=status.HTTP_204_NO_CONTENT)
        async def delete_agent_instance(
            agent_class: str,
            agent_id: str,
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.agent.{agent_class}.{agent_id}"))
            ],
        ) -> Response:
            """
            Delete an agent instance.
            """
            await AgentService.delete_agent_instance(agent_class, agent_id)
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        return self

    def get_agent_instance_threads(self, route: str = "/classes/{agent_class}/instances/{agent_id}/threads") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_agent_instance_threads(
            agent_class: str,
            agent_id: str,
            user: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.agent.{agent_class}.{agent_id}"))
            ],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            page: PageNumber = 1,
            page_size: PageSize = 20,
        ) -> PaginatedThreadsResponse:
            """
            Retrieve the caller's threads with a specific agent instance; agent admins see only their own too.
            """
            total, threads = await AgentService.get_agent_instance_threads(
                agent_class=agent_class,
                agent_id=agent_id,
                t=t,
                page=page,
                page_size=page_size,
                user_id=user.id,
                token_scope=user.token_scope,
            )

            total_pages = (total + page_size - 1) // page_size

            return PaginatedThreadsResponse(
                threads=threads, total=total, page=page, page_size=page_size, total_pages=total_pages
            )

        return self

    def get_all_agent_instances(self, route: str = "/instances") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_all_agent_instances(
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.agent.?>"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            online: Annotated[bool | None, Query(description="Filter by online status")] = None,
            agent_class: Annotated[str | None, Query(description="Filter by agent class")] = None,
            search: Annotated[str | None, Query(description="Search by agent name")] = None,
            page: PageNumber = 1,
            page_size: PageSize = 20,
        ) -> PaginatedAgentInstancesResponse:
            """
            Retrieve one page of the agent instances the caller may see, across all classes, ordered by class,
            name and ID. Items carry what a list shows; the single-instance endpoint returns the full instance.
            Use `?online=true` for online instances only, `?online=false` for offline only.
            Use `?search={agentName}` to search an agent with its name.
            """
            instance_counts, instances = await AgentService.get_agent_instance_page(
                t,
                AccessChecker.from_user(user),
                page=page,
                page_size=page_size,
                online=online,
                agent_class=agent_class,
                search=search,
            )
            total = sum(instance_counts.values())
            return PaginatedAgentInstancesResponse(
                instances=instances,
                instance_counts=instance_counts,
                total=total,
                page=page,
                page_size=page_size,
                total_pages=(total + page_size - 1) // page_size,
            )

        return self

    def initiate_file_upload(
        self, route: str = "/classes/{agent_class}/instances/{agent_id}/files/upload/initiate"
    ) -> Self:
        @self.router.post(route, tags=self.tags)
        async def initiate_file_upload(
            agent_class: str,
            agent_id: str,
            request: AgentFileUploadRequest,
            _: Annotated[
                UserIdentity,
                Security(self.user_with_permission("aihub.user.agent.{agent_class}.{agent_id}")),
            ],
            upload_service: Annotated[AgentFileUploadService, Depends(use_agent_file_upload_service)],
        ) -> AgentFileUploadResponse:
            """Initiate a file upload by generating a presigned PUT URL for the agent's dedicated bucket."""
            presigned_url, file_id = await asyncio.to_thread(
                upload_service.generate_upload_url,
                agent_class=agent_class,
                agent_id=agent_id,
                content_type=request.content_type,
                filename=request.filename,
            )
            return AgentFileUploadResponse(
                upload_url=presigned_url,
                file_id=file_id,
                expires_in=AgentFileUploadService.UPLOAD_URL_LIFETIME_SECONDS,
            )

        return self

    def get_image(self, route: str = "/classes/{agent_class}/instances/{agent_id}/images/{name}") -> Self:
        @self.router.get(route, tags=self.tags, response_class=Response, responses={200: {"content": {"image/*": {}}}})
        async def get_image(
            agent_class: str,
            agent_id: str,
            name: Annotated[str, Path(pattern=r"^[0-9a-f]{64}(\.[a-z0-9]+)?$")],
            _: Annotated[
                UserIdentity,
                Security(self.user_with_permission("aihub.user.agent.{agent_class}.{agent_id}")),
            ],
            upload_service: Annotated[AgentFileUploadService, Depends(use_agent_file_upload_service)],
        ) -> Response:
            """An image sent in a message to the agent, which the message references instead of carrying it.

            Its name is the digest of its content, so it never changes and may be cached for as long as it is kept.
            """
            content, content_type = await asyncio.to_thread(upload_service.read_image, agent_class, agent_id, name)
            if content_type not in StoredImage.MEDIA_TYPES:
                raise HTTPException(status_code=404, detail="Image not found.")
            return Response(
                content=content,
                media_type=content_type,
                headers={
                    "Cache-Control": "private, max-age=604800, immutable",
                    "Content-Disposition": "inline",
                    "Content-Security-Policy": "sandbox; default-src 'none'",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        return self

    def validate_file_upload(
        self, route: str = "/classes/{agent_class}/instances/{agent_id}/files/upload/validate"
    ) -> Self:
        @self.router.post(route, tags=self.tags)
        async def validate_file_upload(
            agent_class: str,
            agent_id: str,
            request: AgentFileBatchValidationRequest,
            user: Annotated[
                UserIdentity,
                Security(self.user_with_permission("aihub.user.agent.{agent_class}.{agent_id}")),
            ],
            upload_service: Annotated[AgentFileUploadService, Depends(use_agent_file_upload_service)],
            background_tasks: BackgroundTasks,
        ) -> AgentFileBatchValidationResponse:
            """Report which of a turn's files the agent's dedicated bucket does not hold.

            Once none is missing, the files are placed in the user's files of the conversation together, after the
            answer is sent, so a slow or unavailable sandbox never holds up or fails the chat.
            """
            missing = await upload_service.missing_files(agent_class, agent_id, request.files)
            if not missing and request.thread_id:
                background_tasks.add_task(
                    UserKnowledgeService.place_attachments,
                    user,
                    request.thread_id,
                    {file.file_id: file.filename for file in request.files},
                    partial(upload_service.read_file, agent_class, agent_id),
                )
            return AgentFileBatchValidationResponse(missing=missing)

        return self
