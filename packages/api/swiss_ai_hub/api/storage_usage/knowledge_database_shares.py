from swiss_ai_hub.core.auth import AccessChecker
from swiss_ai_hub.core.persistence import BucketEntity, TenantMetadataEntity

from swiss_ai_hub.api.storage_usage.instance_tenant import INSTANCE_TENANT
from swiss_ai_hub.api.storage_usage.knowledge_database_share import KnowledgeDatabaseShare


class KnowledgeDatabaseShares:
    """Splits every knowledge database equally among the tenants whose ceiling lets them access it.

    A database belongs to the instance and is granted to tenants through their access rules, so the ceiling is what
    decides: a tenant that could reach the database carries a share whether or not any of its users has a role for it.
    """

    @staticmethod
    def load() -> list[KnowledgeDatabaseShare]:
        return KnowledgeDatabaseShares.compute(
            list(BucketEntity.get_all_buckets()), list(TenantMetadataEntity.objects.only("id", "access_rules"))
        )

    @staticmethod
    def compute(buckets: list[BucketEntity], tenants: list[TenantMetadataEntity]) -> list[KnowledgeDatabaseShare]:
        """The tenant's rules stand in for both tiers of the check, so the answer is the ceiling's alone: namespace
        grants and admin grants count, since either lets the tenant's users see the database."""
        ceilings = {
            tenant.id: AccessChecker(user_access_rules=tenant.access_rules, tenant_access_rules=tenant.access_rules)
            for tenant in sorted(tenants, key=lambda tenant: tenant.id)
        }
        shares: list[KnowledgeDatabaseShare] = []
        for bucket in buckets:
            if bucket.deleting:
                continue
            owners = [
                tenant_id
                for tenant_id, ceiling in ceilings.items()
                if ceiling.has_access_to_knowledge_database(bucket.db_name)
            ] or [INSTANCE_TENANT]
            shares.extend(
                KnowledgeDatabaseShare(
                    bucket=bucket.bucket_name, database=bucket.db_name, tenant=owner, share=1 / len(owners)
                )
                for owner in owners
            )
        return shares
