import asyncio
from typing import Annotated, Self

from fastapi import Depends, HTTPException, Path, Query, Response, Security, status
from mongoengine import connect
from nats.aio.client import Client as NATS
from pymongo import MongoClient
from swiss_ai_hub.core.auth.access.access_checker import AccessChecker
from swiss_ai_hub.core.auth.dependencies.auth_handler import AuthHandler
from swiss_ai_hub.core.auth.identity.user_identity import UserIdentity
from swiss_ai_hub.core.dependencies import use_nats
from swiss_ai_hub.core.events.agent import KnowledgeReference
from swiss_ai_hub.core.generative_ai.document.accessor.s3_anonymous_file_access_service import (
    S3AnonymousFileAccessService,
)
from swiss_ai_hub.core.generative_ai.document.types.ingested_node import IngestedNode
from swiss_ai_hub.core.generative_ai.resources.models.llm.llm_config import LLMConfig
from swiss_ai_hub.core.i18n import LocaleHandler
from swiss_ai_hub.core.infrastructure import MongoSettings, use_s3_service, use_vector_store_factory
from swiss_ai_hub.core.persistence import OpenWebuiKnowledgeEntryEntity
from swiss_ai_hub.core.persistence.rag.vectors import VectorStoreFactory
from swiss_ai_hub.core.routes import TenantScopedController

from swiss_ai_hub.api.decorators.access_catalog import access_catalog_entry
from swiss_ai_hub.api.i18n.api_locale_string import ApiLocaleString
from swiss_ai_hub.api.i18n.dependencies.use_locale import use_locale
from swiss_ai_hub.api.pagination.type.page_number import PageNumber
from swiss_ai_hub.api.pagination.type.page_size import PageSize
from swiss_ai_hub.api.routes.file.dto.signed_url_dto import SignedUrlDto
from swiss_ai_hub.api.routes.knowledge.document_type_count_service import DocumentTypeCountService
from swiss_ai_hub.api.routes.knowledge.dto.batch_delete_documents_request import BatchDeleteDocumentsRequest
from swiss_ai_hub.api.routes.knowledge.dto.batch_delete_documents_response import BatchDeleteDocumentsResponse
from swiss_ai_hub.api.routes.knowledge.dto.create_database_request import CreateDatabaseRequest
from swiss_ai_hub.api.routes.knowledge.dto.create_namespace_request import CreateNamespaceRequest
from swiss_ai_hub.api.routes.knowledge.dto.database_dto import DatabaseDTO
from swiss_ai_hub.api.routes.knowledge.dto.database_response import DatabaseResponse
from swiss_ai_hub.api.routes.knowledge.dto.document_dto import DocumentDTO
from swiss_ai_hub.api.routes.knowledge.dto.document_type_count_dto import DocumentTypeCountDTO
from swiss_ai_hub.api.routes.knowledge.dto.document_type_counts_request import DocumentTypeCountsRequest
from swiss_ai_hub.api.routes.knowledge.dto.document_upload_request import DocumentUploadRequest
from swiss_ai_hub.api.routes.knowledge.dto.document_upload_response import DocumentUploadResponse
from swiss_ai_hub.api.routes.knowledge.dto.document_upload_validation_request import DocumentUploadValidationRequest
from swiss_ai_hub.api.routes.knowledge.dto.document_upload_validation_response import DocumentUploadValidationResponse
from swiss_ai_hub.api.routes.knowledge.dto.ingestor_dto import IngestorDTO
from swiss_ai_hub.api.routes.knowledge.dto.namespace_response import NamespaceResponse
from swiss_ai_hub.api.routes.knowledge.dto.node_summary_dto import NodeSummaryDTO
from swiss_ai_hub.api.routes.knowledge.dto.paginated_documents_response import PaginatedDocumentsResponse
from swiss_ai_hub.api.routes.knowledge.dto.resolve_knowledge_references_request import (
    ResolveKnowledgeReferencesRequest,
)
from swiss_ai_hub.api.routes.knowledge.dto.source_pipeline_dto import SourcePipelineDTO
from swiss_ai_hub.api.routes.knowledge.dto.update_database_source_request import UpdateDatabaseSourceRequest
from swiss_ai_hub.api.routes.knowledge.dto.update_namespace_request import UpdateNamespaceRequest
from swiss_ai_hub.api.routes.knowledge.knowledge_service import KnowledgeService


class KnowledgeController(TenantScopedController):
    name = ApiLocaleString.from_i18n_path("api.controllers.knowledge.name")
    description = ApiLocaleString.from_i18n_path("api.controllers.knowledge.description")
    icon = "mage:book"

    # Generalises this controller's admin guards (`aihub.admin.knowledge[.{database}[.{namespace}]]`): the app is a
    # management surface, while regular users reach knowledge through its user-level routes from the chat and
    # assistants.
    suite_visibility_permission = f"{AccessChecker.ADMIN_PREFIX}knowledge.?>"

    _NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL = "Not authorized to view this database"

    def __init__(
        self,
        *,
        auth: AuthHandler,
        route: str = "/knowledge",
        additionally_required_permission: str | None = None,
        translation_llm_config: LLMConfig | None = None,
    ):
        super().__init__(auth=auth, route=route, additionally_required_permission=additionally_required_permission)
        self.docstore_client: MongoClient = connect(
            host=MongoSettings().CONNECTION_STRING.get_secret_value(), alias="docstore", uuidRepresentation="standard"
        )

        # Two policies, deliberately not one set: a name may be closed to creation while the database
        # already sitting on it stays readable. Both are settings-derived, so they are fixed for the
        # lifetime of the process — changing the legacy visibility needs a restart, as it always did.
        self._reserved_database_names = KnowledgeService.reserved_database_names()
        self._non_browsable_database_names = KnowledgeService.non_browsable_database_names()
        self.translation_llm_config = translation_llm_config

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.see")
    def get_databases(self, route: str = "/databases") -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_databases(
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.?>"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[DatabaseDTO]:
            """
            Returns all available buckets with their namespaces and document counts.
            Gets data from BucketEntity and NamespaceEntity in MongoDB.
            """
            all_databases = KnowledgeService.get_databases(t)
            accessible_databases = []
            access_checker = AccessChecker.from_user(user)
            for db in all_databases:
                if access_checker.has_access_to_knowledge_database(db.name):
                    accessible_namespaces = [
                        ns for ns in db.namespaces if access_checker.has_access_to_knowledge_namespace(db.name, ns.name)
                    ]
                    # Secrets are masked, but hosts, endpoints, tenant ids and folder paths are still the
                    # administrator's business: only the source editor needs them, and it is admin-gated.
                    manages_database = access_checker.has_access(f"aihub.admin.knowledge.{db.name}")
                    accessible_databases.append(
                        DatabaseDTO(
                            name=db.name,
                            display_name=db.display_name,
                            source=db.source,
                            source_configuration=db.source_configuration if manages_database else {},
                            deletable=db.deletable,
                            ingestor=db.ingestor,
                            classification_available=db.classification_available and manages_database,
                            classification_requested_at=db.classification_requested_at,
                            classification_failed_at=db.classification_failed_at,
                            namespaces=accessible_namespaces,
                        )
                    )
            return accessible_databases

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.see")
    def count_document_types(self, route: str = "/document-types") -> Self:
        @self.router.post(route, tags=self.tags, summary="Count the documents of collections by type")
        async def count_document_types(
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.?>"))],
            request: DocumentTypeCountsRequest,
        ) -> list[DocumentTypeCountDTO]:
            """How many documents of the collections ingestion classified as each type, the untyped last, for a
            profile picking the one type it reads. Collections the user may not read are left out."""
            return await DocumentTypeCountService.counts(request.collections, AccessChecker.from_user(user))

        return self

    def resolve_openwebui_references(self, route: str = "/openwebui-references") -> Self:
        @self.router.post(route, tags=self.tags)
        async def resolve_openwebui_references(
            _: Annotated[UserIdentity, Security(self.authenticated_user())],
            request: ResolveKnowledgeReferencesRequest,
        ) -> list[KnowledgeReference]:
            """
            The collections behind the OpenWebUI knowledge entries a chat message referenced with `#`.

            Resolved for anyone signed in, without checking access: the agent checks what the asking user may read and
            tells them about the rest, which it could not if unreadable references were dropped here.
            """
            return await asyncio.to_thread(OpenWebuiKnowledgeEntryEntity.references_for, request.openwebui_ids)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.use")
    def get_documents_for_namespace(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents"
    ) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_documents_for_namespace(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.{database}.{namespace}"))
            ],
            page: PageNumber = 1,
            page_size: PageSize = 20,
            search: Annotated[
                str | None, Query(min_length=1, max_length=200, description="Search by document title or filename")
            ] = None,
            sort_field: Annotated[
                str | None,
                Query(description="Field to sort by: document_title, created_at, updated_at"),
            ] = None,
            sort_order: Annotated[int, Query(description="Sort order: 1 for ascending, -1 for descending")] = 1,
        ) -> PaginatedDocumentsResponse:
            """
            Returns paginated documents for a specific namespace within a database.
            Optionally filter by document title or filename using the search parameter.
            Supports sorting by document_title, created_at, or updated_at.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            total, documents = KnowledgeService.get_paginated_documents(
                db=database,
                namespace=namespace,
                page=page,
                page_size=page_size,
                search=search,
                sort_field=sort_field,
                sort_order=sort_order,
            )

            total_pages = (total + page_size - 1) // page_size

            return PaginatedDocumentsResponse(
                documents=documents, total=total, page=page, page_size=page_size, total_pages=total_pages
            )

        return self

    def get_document_by_id(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/{document_id}"
    ) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_document_by_id(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            document_id: Annotated[str, Path(title="Document ID")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.{database}.{namespace}"))
            ],
        ) -> DocumentDTO:
            """
            Returns a single document by its ID.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return KnowledgeService.get_document_by_id(db=database, namespace=namespace, document_id=document_id)

        return self

    def get_nodes_for_document(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/{document_id}/nodes"
    ) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_nodes_for_document(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            document_id: Annotated[str, Path(title="Document ID")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.{database}.{namespace}"))
            ],
            vector_store_factory: Annotated[VectorStoreFactory, Depends(use_vector_store_factory)],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[IngestedNode]:
            """
            Returns nodes for a given document.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return KnowledgeService.get_nodes(
                db=database,
                namespace=namespace,
                document_id=document_id,
                vector_store_factory=vector_store_factory,
                t=t,
            )

        return self

    def get_summary_nodes_for_document(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/{document_id}/summaries"
    ) -> Self:
        @self.router.get(route, tags=self.tags)
        async def get_summary_nodes_for_document(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            document_id: Annotated[str, Path(title="Document ID")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.{database}.{namespace}"))
            ],
            vector_store_factory: Annotated[VectorStoreFactory, Depends(use_vector_store_factory)],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[NodeSummaryDTO]:
            """
            Returns nodes for a given document.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return KnowledgeService.get_summary_nodes(
                db=database,
                namespace=namespace,
                document_id=document_id,
                vector_store_factory=vector_store_factory,
                t=t,
            )

        return self

    def get_ingestors(self, route: str = "/ingestors") -> Self:
        @self.router.get(route, tags=self.tags, summary="Get selectable ingestion pipelines")
        async def get_ingestors(
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[IngestorDTO]:
            """
            Returns the ingestion pipelines that can be assigned to a new knowledge database.
            """
            return KnowledgeService.get_ingestors(t)

        return self

    def get_source_pipelines(self, route: str = "/source-pipelines") -> Self:
        @self.router.get(route, tags=self.tags, summary="Get selectable source pipelines")
        async def get_source_pipelines(
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> list[SourcePipelineDTO]:
            """
            Returns the source pipelines a knowledge database can be filled from, with their configuration forms.
            """
            return KnowledgeService.get_source_pipelines(t)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.manage_database")
    def update_database_source(self, route: str = "/databases/{database}/source") -> Self:
        @self.router.put(route, tags=self.tags, summary="Set or clear a knowledge database's source")
        async def update_database_source(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: UpdateDatabaseSourceRequest,
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> DatabaseResponse:
            """
            Replaces the database's source and its configuration; secrets resubmitted as the mask keep their stored
            value. Takes effect on the source pipeline's next run.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return await KnowledgeService.update_database_source(database, request, t, user)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.manage_database")
    def request_classification(self, route: str = "/databases/{database}/classification") -> Self:
        @self.router.post(route, tags=self.tags, summary="Request classification of a database's documents")
        async def request_classification(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> DatabaseResponse:
            """
            Asks the ingestion pipeline to classify the documents the database already holds, from their stored
            text: those ingested before classification existed, or classified by an older version. Returns the
            database with the pending request; 409 when its pipeline does not classify or it switched classification
            off.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return KnowledgeService.request_classification(database, t)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.create")
    def create_database(self, route: str = "/databases/{database}") -> Self:
        @self.router.post(route, tags=self.tags)
        async def create_database(
            # Deliberately the same loose pattern as every other route: a stricter one here would be
            # answered by FastAPI with a 422 whose body is a regex mismatch, before the handler runs, so
            # the caller would never see the service's message naming the actual rule.
            database: Annotated[
                str,
                Path(
                    title="Database name",
                    description="Lowercase letters and digits, starting with a letter, 3 to 63 characters",
                    pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$",
                ),
            ],
            request: CreateDatabaseRequest,
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
        ) -> DatabaseResponse:
            """
            Creates a new self-service knowledge database (bucket) ingested by the document ingestion pipeline.
            """
            if database in self._reserved_database_names:
                raise HTTPException(
                    status_code=400, detail=f"Database name '{database}' is reserved and cannot be used."
                )
            return await KnowledgeService.create_database(database, request, t, s3_service, user)

        return self

    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.manage_database")
    def create_namespace(self, route: str = "/databases/{database}/namespaces/{namespace}") -> Self:
        @self.router.post(route, tags=self.tags)
        async def create_namespace(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: CreateNamespaceRequest,
            user: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}"))],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> NamespaceResponse:
            """
            Creates a new namespace (folder) in the specified database.
            """
            return await KnowledgeService.create_namespace(
                database, namespace, request, t, user, self.translation_llm_config
            )

        return self

    def update_namespace(self, route: str = "/databases/{database}/namespaces/{namespace}") -> Self:
        @self.router.put(route, tags=self.tags)
        async def update_namespace(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: UpdateNamespaceRequest,
            user: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
            t: Annotated[LocaleHandler, Depends(use_locale)],
        ) -> NamespaceResponse:
            """
            Updates display name and description for an existing namespace.
            """
            return await KnowledgeService.update_namespace(
                database, namespace, request, t, user, self.translation_llm_config
            )

        return self

    # The one annotated admin guard at namespace depth, and so what gives each folder its own "Manage" row in the
    # role and tenant editors. Every folder-level admin route shares this guard, so one entry covers them all.
    @access_catalog_entry(i18n_path="api.access.capabilities.ops.knowledge.manage")
    def initiate_document_upload(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/upload/initiate"
    ) -> Self:
        @self.router.post(route, tags=self.tags)
        async def initiate_document_upload(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: DocumentUploadRequest,
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
        ) -> DocumentUploadResponse:
            """
            Initiates file upload by generating a presigned S3/MinIO URL.

            This endpoint validates the upload request and returns a presigned URL
            that allows the client to upload the file directly to S3/MinIO storage.
            """
            return await KnowledgeService.initiate_document_upload(database, namespace, request, s3_service)

        return self

    def validate_document_upload(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/upload/validate"
    ) -> Self:
        @self.router.post(route, tags=self.tags)
        async def validate_document_upload(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: DocumentUploadValidationRequest,
            nc: Annotated[NATS, Depends(use_nats)],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
        ) -> DocumentUploadValidationResponse:
            """
            Validates whether a file was successfully uploaded to the datalake.

            This endpoint checks if a file exists in the configured datalake storage
            (S3/MinIO or Azure Blob Storage) after a presigned URL upload, and publishes
            a SourceUpdatedEvent to NATS to trigger downstream pipeline processing.
            """
            return await KnowledgeService.validate_document_upload(nc, database, namespace, request, s3_service)

        return self

    def get_document_url(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/{document_id}/url"
    ) -> Self:
        @self.router.get(route, tags=self.tags, summary="Get signed document URL")
        async def get_document_url(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            document_id: Annotated[str, Path(title="Document ID")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.{database}.{namespace}"))
            ],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
            download: Annotated[
                bool, Query(description="Force a browser download (Content-Disposition: attachment) instead of preview")
            ] = False,
        ) -> SignedUrlDto:
            """Generates a presigned URL for a document's source file (inline preview, or attachment download)."""
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            url = KnowledgeService.get_document_url(
                db=database,
                namespace=namespace,
                document_id=document_id,
                s3_service=s3_service,
                as_attachment=download,
            )
            return SignedUrlDto(url=url)

        return self

    def get_supported_file_types(self, route: str = "/supported-types") -> Self:
        @self.router.get(route, tags=self.tags, summary="Get supported file types")
        async def get_supported_file_types(
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.user.knowledge.?>"))],
        ) -> list[str]:
            """
            Returns a list of supported file extensions (e.g., [".pdf", ".docx"])
            that can be used for client-side validation.
            """
            return KnowledgeService.get_supported_file_types()

        return self

    def delete_document(
        self, route: str = "/databases/{database}/namespaces/{namespace}/documents/{document_id}"
    ) -> Self:
        @self.router.delete(route, tags=self.tags, status_code=status.HTTP_202_ACCEPTED, summary="Delete document")
        async def delete_document(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            document_id: Annotated[str, Path(title="Document ID")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
            nc: Annotated[NATS, Depends(use_nats)],
        ) -> Response:
            """
            Deletes the document's source file from the data lake and schedules cleanup of the
            doc store and vector store via the pipeline's reconciliation.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            await KnowledgeService.delete_document(
                nc=nc,
                db=database,
                namespace=namespace,
                document_id=document_id,
                s3_service=s3_service,
            )
            return Response(status_code=status.HTTP_202_ACCEPTED)

        return self

    def delete_database(self, route: str = "/databases/{database}") -> Self:
        @self.router.delete(
            route, tags=self.tags, status_code=status.HTTP_202_ACCEPTED, summary="Delete a knowledge database"
        )
        async def delete_database(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            _: Annotated[UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}"))],
        ) -> Response:
            """
            Schedules asynchronous teardown of a whole knowledge database — its Milvus collection, doc-store
            database and S3 bucket — via the pipeline's Dagster teardown job. Returns immediately with 202.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            KnowledgeService.delete_database(database=database)
            return Response(status_code=status.HTTP_202_ACCEPTED)

        return self

    def delete_namespace(self, route: str = "/databases/{database}/namespaces/{namespace}") -> Self:
        @self.router.delete(route, tags=self.tags, status_code=status.HTTP_202_ACCEPTED, summary="Delete a namespace")
        async def delete_namespace(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
        ) -> Response:
            """
            Schedules asynchronous teardown of one namespace — its S3 folder, doc-store rows and Milvus
            vectors (deleted by metadata filter, never a partition drop). Returns immediately with 202.
            """
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            KnowledgeService.delete_namespace(database=database, namespace=namespace)
            return Response(status_code=status.HTTP_202_ACCEPTED)

        return self

    def batch_delete_documents(self, route: str = "/databases/{database}/namespaces/{namespace}/documents") -> Self:
        @self.router.delete(
            route, tags=self.tags, status_code=status.HTTP_202_ACCEPTED, summary="Delete multiple documents"
        )
        async def batch_delete_documents(
            database: Annotated[str, Path(title="Database name", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            namespace: Annotated[str, Path(title="Namespace", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 _\-]*$")],
            request: BatchDeleteDocumentsRequest,
            _: Annotated[
                UserIdentity, Security(self.user_with_permission("aihub.admin.knowledge.{database}.{namespace}"))
            ],
            s3_service: Annotated[S3AnonymousFileAccessService, Depends(use_s3_service)],
            nc: Annotated[NATS, Depends(use_nats)],
        ) -> BatchDeleteDocumentsResponse:
            """Best-effort scheduling of multiple document deletions with a per-document result."""
            if database in self._non_browsable_database_names:
                raise HTTPException(status_code=403, detail=self._NOT_AUTHORIZED_TO_VIEW_DATABASE_DETAIL)
            return await KnowledgeService.batch_delete_documents(
                nc=nc,
                db=database,
                namespace=namespace,
                document_ids=request.document_ids,
                s3_service=s3_service,
            )

        return self
