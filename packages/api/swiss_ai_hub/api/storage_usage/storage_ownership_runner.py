import logging
import time

from mongoengine import connect, disconnect
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, MetricExporter, MetricExportResult
from opentelemetry.sdk.resources import Resource
from pymilvus import MilvusClient
from swiss_ai_hub.core.infrastructure import AIHubSettings, MilvusSettings, MongoSettings, OpenTelemetrySettings

from swiss_ai_hub.api.storage_usage.knowledge_database_share import KnowledgeDatabaseShare
from swiss_ai_hub.api.storage_usage.knowledge_database_shares import KnowledgeDatabaseShares
from swiss_ai_hub.api.storage_usage.memory_shares import MemoryShares

logger = logging.getLogger(__name__)

SERVICE_NAME = "aihub-storage-ownership"
DATABASE_SHARE_METRIC = "aihub_knowledge_database_tenant_share"
MEMORY_ROWS_METRIC = "aihub_memory_rows"
TIMESTAMP_METRIC = "aihub_storage_ownership_timestamp_seconds"


class StorageOwnershipRunner:
    """Publishes who owns which part of the knowledge databases and memories, once, and exits.

    The backends already report sizes; this only reports shares, which dashboards multiply by those sizes. Run as
    ``python -m swiss_ai_hub.api.storage_usage.storage_ownership_runner`` with the API's environment.
    """

    def __init__(self, exporter: MetricExporter):
        self._exporter = exporter

    @classmethod
    def run(cls) -> None:
        logging.basicConfig(level=logging.INFO)
        exporter = OpenTelemetrySettings().create_metric_exporter()
        database_shares, memory_rows = cls._read_ownership()
        cls(exporter).publish(database_shares, memory_rows, time.time())
        logger.info(
            f"Published {len(database_shares)} knowledge database shares and memory rows of {len(memory_rows)} tenants"
        )

    @staticmethod
    def _read_ownership() -> tuple[list[KnowledgeDatabaseShare], dict[str, float]]:
        milvus_settings = MilvusSettings()
        connect(
            db=AIHubSettings().MONGO_MAIN_DB_NAME,
            host=MongoSettings().CONNECTION_STRING.get_secret_value(),
            uuidRepresentation="standard",
        )
        milvus = MilvusClient(uri=milvus_settings.URL, token=milvus_settings.get_token())
        try:
            return KnowledgeDatabaseShares.load(), MemoryShares.load(milvus)
        finally:
            milvus.close()
            disconnect()

    def publish(
        self,
        database_shares: list[KnowledgeDatabaseShare],
        memory_rows: dict[str, float],
        published_at: float,
    ) -> None:
        """Collects the gauges and exports them in one call whose result is checked.

        Not ``MeterProvider.force_flush``: its reader logs a failed export and still reports success, which would let
        the job end green while the collector received nothing. The provider is never made global, for the reason
        ``OpenTelemetrySettings.configure_metrics`` gives.
        """
        reader = InMemoryMetricReader()
        provider = MeterProvider(
            resource=Resource.create({"service.name": SERVICE_NAME}), metric_readers=[reader], shutdown_on_exit=False
        )
        meter = provider.get_meter(__name__)
        share_gauge = meter.create_gauge(
            DATABASE_SHARE_METRIC, description="Fraction of a knowledge database booked to a tenant"
        )
        for database_share in database_shares:
            share_gauge.set(
                database_share.share,
                {"bucket": database_share.bucket, "database": database_share.database, "tenant": database_share.tenant},
            )
        rows_gauge = meter.create_gauge(MEMORY_ROWS_METRIC, description="Rows of the memories collection per tenant")
        for tenant, rows in memory_rows.items():
            rows_gauge.set(rows, {"tenant": tenant})
        meter.create_gauge(TIMESTAMP_METRIC, description="When storage ownership was last published").set(published_at)
        metrics_data = reader.get_metrics_data()
        provider.shutdown()
        try:
            if self._exporter.export(metrics_data) is not MetricExportResult.SUCCESS:
                raise RuntimeError("The collector did not accept the storage ownership metrics.")
        finally:
            self._exporter.shutdown()


if __name__ == "__main__":
    StorageOwnershipRunner.run()
