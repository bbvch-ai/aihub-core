# Storage Ownership Published as Tenant Shares

## Context

Operators of the Kubernetes instances want disk usage per tenant in Grafana. The storage backends already report how
much each knowledge database and the memory collection take: a knowledge database is one S3 bucket on SeaweedFS, one
FerretDB database and one Milvus collection, and the memories of every tenant share one Milvus collection, `memories`.
What no backend knows is who owns what.

A knowledge database belongs to the instance, not to a tenant. Tenants reach it through the access rules of their
ceiling, and one database can be granted to several tenants. In `memories`, an organization memory carries its tenant,
while a user memory carries only its user, who can belong to several tenants.

## Decision Drivers

- **Sizes stay with the backends.** Reading bucket, database or collection sizes in the application would duplicate the
  backends' metrics and age differently from them.
- **Tenants add up to the instance.** Summing every tenant's storage must give the instance total, so nothing is counted
  twice and nothing is left out.
- **No change to the running API.** Ownership changes rarely; computing it must not load the process that serves
  requests.

## Decision

### 1. The application publishes shares, dashboards multiply

A job (`StorageOwnershipRunner`, run as `python -m swiss_ai_hub.api.storage_usage.storage_ownership_runner` with the
API's image and environment) reads ownership once, publishes it as OTLP metrics to the instance's collector and exits:

- `aihub_knowledge_database_tenant_share{bucket, database, tenant}`, between 0 and 1.
- `aihub_memory_rows{tenant}`, fractional where a user's rows are split.
- `aihub_storage_ownership_timestamp_seconds`, when the job last published.

Dashboards multiply backend sizes by these shares: S3 sizes joined on `bucket`, FerretDB and Milvus sizes on `database`.
The two names usually match but can differ on rows adopted from older deployments, so both are published. The bucket is
published as `BucketEntity.bucket_name`, which is the name the bucket is created with on SeaweedFS; no instance prefix
is added. A tenant's memory bytes are the size of `memories` times its rows over all rows.

The job builds its own `MeterProvider` and never sets the global one. It exports through one explicit call and fails
when the collector does not accept it, because the SDK's flush logs a failed export and still reports success.

### 2. A knowledge database is split equally among the tenants that can access it

Each tenant's ceiling (`TenantMetadataEntity.access_rules`) is tested with `AccessChecker` against
`aihub.user.knowledge.<db_name>.?>`. A grant at namespace level counts, and so does an admin grant, which implies user
access; a wildcard ceiling such as `aihub.user.>` gives a tenant a share of every database. N tenants carry 1/N each. A
database no tenant can access is booked to the tenant `instance`. Databases being deleted are left out. No tenant is
excluded.

Splitting by use (documents read, queries made) was rejected: it needs usage data nobody records, and the tenants would
still pay for the disk a database takes while nobody queries it.

### 3. User memories are split among the user's tenants

Organization memories count for the tenant in `_tenant_id`. A user's memories are split equally among the tenants the
user belongs to (`UserTenantRoleEntity`), and booked to `instance` when the user belongs to none. Only the `metadata`
field of `memories` is read, never the vectors.

### 4. Daily, with a short retention in the collector

The job runs once a day. The collector keeps a published value for just over a day, so a share that no longer exists
disappears after the next run. After a change of access, the old and the new shares of a database can both be present
for up to an hour after that run. VictoriaMetrics keeps seven days, which is the longest history the dashboards can
show.

## Consequences

- A database a sysadmin creates is granted to the tenant the sysadmin acts in, so that tenant carries a share until its
  access is revoked. Revoking it after sharing the database with the customer tenants is part of the process, not of the
  code.
- A tenant's figure moves when another tenant gains or loses access to a database it shares, without any change of its
  own.
- Storage outside knowledge databases and memories (uploads, agent files, parse cache, event history) is not attributed
  to tenants by this job.
