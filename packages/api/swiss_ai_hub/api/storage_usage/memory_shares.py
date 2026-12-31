from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from typing import Any

from pymilvus import MilvusClient
from swiss_ai_hub.core.infrastructure import MemoryType
from swiss_ai_hub.core.persistence import UserTenantRoleEntity

from swiss_ai_hub.api.storage_usage.instance_tenant import INSTANCE_TENANT

MEMORIES_COLLECTION = "memories"
METADATA_BATCH_SIZE = 1000


class MemoryShares:
    """Books the rows of the shared memories collection to tenants.

    An organization memory carries its tenant. A user memory carries only its user, who can belong to several tenants,
    so the user's rows are split equally among them.
    """

    @staticmethod
    def load(milvus: MilvusClient) -> dict[str, float]:
        if not milvus.has_collection(MEMORIES_COLLECTION):
            return {}
        return MemoryShares.compute(MemoryShares._metadata_rows(milvus))

    @staticmethod
    def _metadata_rows(milvus: MilvusClient) -> Iterator[dict[str, Any]]:
        """Only the metadata field is read: the vectors are what makes the collection large."""
        iterator = milvus.query_iterator(
            MEMORIES_COLLECTION, batch_size=METADATA_BATCH_SIZE, filter="", output_fields=["metadata"]
        )
        try:
            while batch := iterator.next():
                yield from (row.get("metadata") or {} for row in batch)
        finally:
            iterator.close()

    @staticmethod
    def compute(metadata_rows: Iterable[dict[str, Any]]) -> dict[str, float]:
        """Rows are counted per user first, so membership is looked up once per user rather than once per row."""
        tenant_rows: defaultdict[str, float] = defaultdict(float)
        user_rows: Counter[str | None] = Counter()
        for metadata in metadata_rows:
            if metadata.get("_type") == MemoryType.ORGANIZATION_MEMORY.value:
                tenant_rows[metadata.get("_tenant_id") or INSTANCE_TENANT] += 1
            else:
                user_rows[metadata.get("user_id")] += 1
        for user_id, rows in user_rows.items():
            tenant_ids = sorted(set(UserTenantRoleEntity.get_tenant_ids_for_user(user_id))) if user_id else []
            owners = tenant_ids or [INSTANCE_TENANT]
            for owner in owners:
                tenant_rows[owner] += rows / len(owners)
        return dict(tenant_rows)
