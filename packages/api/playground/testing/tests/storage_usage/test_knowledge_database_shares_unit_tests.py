import math

from swiss_ai_hub.core.persistence import BucketEntity, TenantMetadataEntity

from swiss_ai_hub.api.storage_usage import KnowledgeDatabaseShare, KnowledgeDatabaseShares


def _bucket(db_name: str, bucket_name: str | None = None, deleting: bool = False) -> BucketEntity:
    return BucketEntity(bucket_name=bucket_name or db_name, db_name=db_name, deleting=deleting)


def _tenant(tenant_id: str, *access_rules: str) -> TenantMetadataEntity:
    return TenantMetadataEntity(id=tenant_id, name=tenant_id, access_rules=list(access_rules))


def _shares_by_tenant(shares: list[KnowledgeDatabaseShare]) -> dict[str, float]:
    return {share.tenant: share.share for share in shares}


def test_should_book_the_whole_database_to_the_tenant_when_only_one_can_access_it():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contracts")],
        [_tenant("acme", "aihub.user.knowledge.contracts"), _tenant("globex", "aihub.user.knowledge.other")],
    )

    assert shares == [KnowledgeDatabaseShare(bucket="contracts", database="contracts", tenant="acme", share=1)]


def test_should_split_equally_when_three_tenants_can_access_the_database():
    tenants = [_tenant(tenant_id, "aihub.user.knowledge.contracts") for tenant_id in ("a", "b", "c")]

    shares = KnowledgeDatabaseShares.compute([_bucket("contracts")], tenants)

    assert _shares_by_tenant(shares) == {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}
    assert math.isclose(sum(share.share for share in shares), 1)


def test_should_book_the_database_to_the_instance_when_no_tenant_can_access_it():
    shares = KnowledgeDatabaseShares.compute([_bucket("orphan")], [_tenant("acme", "aihub.user.knowledge.contracts")])

    assert _shares_by_tenant(shares) == {"instance": 1}


def test_should_count_a_grant_of_a_single_namespace_as_access_to_the_database():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contracts")], [_tenant("acme", "aihub.user.knowledge.contracts.reports")]
    )

    assert _shares_by_tenant(shares) == {"acme": 1}


def test_should_count_an_admin_grant_as_access_to_the_database():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contracts")], [_tenant("acme", "aihub.admin.knowledge.contracts")]
    )

    assert _shares_by_tenant(shares) == {"acme": 1}


def test_should_give_a_tenant_with_a_wildcard_ceiling_a_share_of_every_database():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contracts"), _bucket("manuals")],
        [_tenant("sysadmin", "aihub.user.>"), _tenant("acme", "aihub.user.knowledge.contracts")],
    )

    assert {(share.database, share.tenant): share.share for share in shares} == {
        ("contracts", "acme"): 0.5,
        ("contracts", "sysadmin"): 0.5,
        ("manuals", "sysadmin"): 1,
    }


def test_should_skip_databases_being_deleted():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contracts", deleting=True)], [_tenant("acme", "aihub.user.knowledge.contracts")]
    )

    assert shares == []


def test_should_match_access_on_the_database_name_and_publish_the_bucket_name_when_they_differ():
    shares = KnowledgeDatabaseShares.compute(
        [_bucket("contractsdb", bucket_name="legacy-contracts")], [_tenant("acme", "aihub.user.knowledge.contractsdb")]
    )

    assert shares == [KnowledgeDatabaseShare(bucket="legacy-contracts", database="contractsdb", tenant="acme", share=1)]
