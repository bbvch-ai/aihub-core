from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from mongoengine import DoesNotExist
from swiss_ai_hub.core.persistence.rag.datalake.entities import IngestorType

from swiss_ai_hub.api.routes.knowledge.knowledge_service import KnowledgeService

_SERVICE_MODULE = "swiss_ai_hub.api.routes.knowledge.knowledge_service"

DATABASE = "researchdocs"
BUCKET_ID = "bucket-1"
NAMESPACE = "reports"
NAMESPACE_ID = "ns-1"


def _bucket(**overrides) -> MagicMock:
    defaults = dict(
        id=BUCKET_ID,
        bucket_name=DATABASE,
        db_name=DATABASE,
        source=None,
        ingestor=IngestorType.DOCUMENT_INGESTION.value,
    )
    defaults.update(overrides)
    return MagicMock(**defaults)


class TestDeleteDatabase:
    @pytest.mark.asyncio
    async def test_marks_the_bucket_and_all_its_namespaces_deleting(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()

            await KnowledgeService.delete_database(database=DATABASE)

        bucket_cls.mark_deleting.assert_called_once_with(BUCKET_ID)
        namespace_cls.mark_all_deleting_for_bucket.assert_called_once_with(BUCKET_ID)

    @pytest.mark.asyncio
    async def test_returns_404_when_the_database_does_not_exist(self):
        with patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls:
            bucket_cls.get_bucket_by_db_name.side_effect = DoesNotExist

            with pytest.raises(HTTPException) as exc_info:
                await KnowledgeService.delete_database(database=DATABASE)

        assert exc_info.value.status_code == 404
        bucket_cls.mark_deleting.assert_not_called()

    @pytest.mark.asyncio
    async def test_allows_deleting_a_sourced_database(self):
        """Tearing a sourced database down ends its sync; nothing refills it, unlike the deploy-bound legacy ones."""
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket(source="rclone")
            namespace_cls.get_namespaces_by_bucket.return_value = []

            await KnowledgeService.delete_database(database=DATABASE)

        bucket_cls.mark_deleting.assert_called_once()

    @pytest.mark.parametrize("legacy_ingestor", [IngestorType.DEFAULT_RAG.value, IngestorType.SHARED_RAG.value])
    @pytest.mark.asyncio
    async def test_refuses_to_delete_a_legacy_database(self, legacy_ingestor):
        with patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls:
            bucket_cls.get_bucket_by_db_name.return_value = _bucket(ingestor=legacy_ingestor)

            with pytest.raises(HTTPException) as exc_info:
                await KnowledgeService.delete_database(database=DATABASE)

        assert exc_info.value.status_code == 403
        bucket_cls.mark_deleting.assert_not_called()


class TestDeleteNamespace:
    @pytest.mark.asyncio
    async def test_marks_only_the_namespace_deleting(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespace_by_bucket_and_name.return_value = MagicMock(
                id=NAMESPACE_ID, namespace_name=NAMESPACE, folder_name=NAMESPACE
            )

            await KnowledgeService.delete_namespace(database=DATABASE, namespace=NAMESPACE)

        namespace_cls.mark_deleting.assert_called_once_with(NAMESPACE_ID)
        namespace_cls.mark_all_deleting_for_bucket.assert_not_called()
        bucket_cls.mark_deleting.assert_not_called()

    @pytest.mark.asyncio
    async def test_returns_404_when_the_namespace_does_not_exist(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespace_by_bucket_and_name.side_effect = DoesNotExist

            with pytest.raises(HTTPException) as exc_info:
                await KnowledgeService.delete_namespace(database=DATABASE, namespace=NAMESPACE)

        assert exc_info.value.status_code == 404
        namespace_cls.mark_deleting.assert_not_called()

    @pytest.mark.asyncio
    async def test_refuses_a_namespace_delete_on_a_sourced_database(self):
        """The source would recreate the folder on its next run; the namespace is managed at the source."""
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket(source="rclone")

            with pytest.raises(HTTPException) as exc_info:
                await KnowledgeService.delete_namespace(database=DATABASE, namespace=NAMESPACE)

        assert exc_info.value.status_code == 403
        namespace_cls.mark_deleting.assert_not_called()

    @pytest.mark.parametrize("legacy_ingestor", [IngestorType.DEFAULT_RAG.value, IngestorType.SHARED_RAG.value])
    @pytest.mark.asyncio
    async def test_allows_namespace_deletion_inside_a_legacy_database(self, legacy_ingestor):
        """The whole legacy database is undeletable, but its namespaces are not: the frozen images carry the
        teardown sensor from v0.320.1, so the flag this sets is a queue something actually reads."""
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket(ingestor=legacy_ingestor)
            namespace_cls.get_namespace_by_bucket_and_name.return_value = MagicMock(
                id=NAMESPACE_ID, namespace_name=NAMESPACE, folder_name=NAMESPACE
            )

            await KnowledgeService.delete_namespace(database=DATABASE, namespace=NAMESPACE)

        namespace_cls.mark_deleting.assert_called_once_with(NAMESPACE_ID)
        bucket_cls.mark_deleting.assert_not_called()


class TestDeleteRevokesAccess:
    @pytest.mark.asyncio
    async def test_revokes_the_database_and_every_namespace_rule_and_role(self):
        """Grants outlive the rows they name unless delete revokes them, leaving inert rules to pile up. The
        subtree forms matter most: left behind, they hand a later database of the same name to the tenants
        that held the deleted one."""
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
            patch(f"{_SERVICE_MODULE}.TenantMetadataEntity", new_callable=AsyncMock) as tenant_cls,
            patch(f"{_SERVICE_MODULE}.RoleEntity", new_callable=AsyncMock) as role_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespaces_by_bucket.return_value = [MagicMock(namespace_name=NAMESPACE)]

            await KnowledgeService.delete_database(database=DATABASE)

        revoked = tenant_cls.revoke_access_rule_from_all_tenants.call_args.args[0]
        assert set(revoked) == {
            f"aihub.user.knowledge.{DATABASE}",
            f"aihub.user.knowledge.{DATABASE}.>",
            f"aihub.admin.knowledge.{DATABASE}",
            f"aihub.admin.knowledge.{DATABASE}.>",
            f"aihub.user.knowledge.{DATABASE}.{NAMESPACE}",
            f"aihub.admin.knowledge.{DATABASE}.{NAMESPACE}",
        }
        deleted_roles = {call.args[0] for call in role_cls.delete_role_from_all_tenants.call_args_list}
        assert deleted_roles == {"KnowledgeResearchdocsAdmin", "KnowledgeResearchdocsReportsAdmin"}

    @pytest.mark.asyncio
    async def test_a_revoke_failure_does_not_block_the_teardown_flags(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
            patch(f"{_SERVICE_MODULE}.TenantMetadataEntity", new_callable=AsyncMock) as tenant_cls,
            patch(f"{_SERVICE_MODULE}.RoleEntity", new_callable=AsyncMock),
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespaces_by_bucket.return_value = []
            tenant_cls.revoke_access_rule_from_all_tenants.side_effect = RuntimeError("tenant store unavailable")

            await KnowledgeService.delete_database(database=DATABASE)

        bucket_cls.mark_deleting.assert_called_once_with(BUCKET_ID)

    @pytest.mark.asyncio
    async def test_a_namespace_delete_revokes_only_that_namespace(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
            patch(f"{_SERVICE_MODULE}.TenantMetadataEntity", new_callable=AsyncMock) as tenant_cls,
            patch(f"{_SERVICE_MODULE}.RoleEntity", new_callable=AsyncMock) as role_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespace_by_bucket_and_name.return_value = MagicMock(
                id=NAMESPACE_ID, namespace_name=NAMESPACE, folder_name=NAMESPACE
            )

            await KnowledgeService.delete_namespace(database=DATABASE, namespace=NAMESPACE)

        assert set(tenant_cls.revoke_access_rule_from_all_tenants.call_args.args[0]) == {
            f"aihub.user.knowledge.{DATABASE}.{NAMESPACE}",
            f"aihub.admin.knowledge.{DATABASE}.{NAMESPACE}",
        }
        role_cls.delete_role_from_all_tenants.assert_called_once_with("KnowledgeResearchdocsReportsAdmin")
        role_cls.revoke_access_rules_under_from_all_roles.assert_called_once_with(
            [f"aihub.user.knowledge.{DATABASE}.{NAMESPACE}", f"aihub.admin.knowledge.{DATABASE}.{NAMESPACE}"]
        )

    @pytest.mark.asyncio
    async def test_a_database_delete_revokes_its_subtree_from_every_role(self):
        """An admin-built role can name the database in any shape, so roles are cleaned by subtree, not by the
        exact rules a create granted (aihub-core-private#497)."""
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
            patch(f"{_SERVICE_MODULE}.TenantMetadataEntity", new_callable=AsyncMock),
            patch(f"{_SERVICE_MODULE}.RoleEntity", new_callable=AsyncMock) as role_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespaces_by_bucket.return_value = []

            await KnowledgeService.delete_database(database=DATABASE)

        role_cls.revoke_access_rules_under_from_all_roles.assert_awaited_once_with(
            [f"aihub.user.knowledge.{DATABASE}", f"aihub.admin.knowledge.{DATABASE}"]
        )

    @pytest.mark.asyncio
    async def test_a_role_revoke_failure_does_not_block_the_teardown_flags(self):
        with (
            patch(f"{_SERVICE_MODULE}.BucketEntity") as bucket_cls,
            patch(f"{_SERVICE_MODULE}.NamespaceEntity") as namespace_cls,
            patch(f"{_SERVICE_MODULE}.TenantMetadataEntity", new_callable=AsyncMock),
            patch(f"{_SERVICE_MODULE}.RoleEntity", new_callable=AsyncMock) as role_cls,
        ):
            bucket_cls.get_bucket_by_db_name.return_value = _bucket()
            namespace_cls.get_namespaces_by_bucket.return_value = []
            role_cls.revoke_access_rules_under_from_all_roles.side_effect = RuntimeError("role store unavailable")

            await KnowledgeService.delete_database(database=DATABASE)

        bucket_cls.mark_deleting.assert_called_once_with(BUCKET_ID)
