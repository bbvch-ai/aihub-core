import pytest
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData

from swiss_ai_hub.api.storage_usage import KnowledgeDatabaseShare, StorageOwnershipRunner


class FakeExporter(MetricExporter):
    def __init__(self, result: MetricExportResult = MetricExportResult.SUCCESS):
        super().__init__()
        self.result = result
        self.exported: list[MetricsData] = []
        self.shut_down = False

    def export(self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs) -> MetricExportResult:
        self.exported.append(metrics_data)
        return self.result

    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        return True

    def shutdown(self, timeout_millis: float = 30_000, **kwargs) -> None:
        self.shut_down = True


SHARES = [
    KnowledgeDatabaseShare(bucket="contracts", database="contracts", tenant="acme", share=0.5),
    KnowledgeDatabaseShare(bucket="contracts", database="contracts", tenant="globex", share=0.5),
]


def _points_by_metric(metrics_data: MetricsData) -> dict[str, list[tuple[dict, float]]]:
    return {
        metric.name: [(dict(point.attributes), point.value) for point in metric.data.data_points]
        for resource_metrics in metrics_data.resource_metrics
        for scope_metrics in resource_metrics.scope_metrics
        for metric in scope_metrics.metrics
    }


def test_should_export_shares_memory_rows_and_timestamp_in_one_export():
    exporter = FakeExporter()

    StorageOwnershipRunner(exporter).publish(SHARES, {"acme": 2.5}, published_at=1_765_843_200.0)

    [metrics_data] = exporter.exported
    points = _points_by_metric(metrics_data)
    assert sorted(points["aihub_knowledge_database_tenant_share"], key=lambda point: point[0]["tenant"]) == [
        ({"bucket": "contracts", "database": "contracts", "tenant": "acme"}, 0.5),
        ({"bucket": "contracts", "database": "contracts", "tenant": "globex"}, 0.5),
    ]
    assert points["aihub_memory_rows"] == [({"tenant": "acme"}, 2.5)]
    assert points["aihub_storage_ownership_timestamp_seconds"] == [({}, 1_765_843_200.0)]
    assert exporter.shut_down


def test_should_fail_when_the_collector_does_not_accept_the_export():
    exporter = FakeExporter(MetricExportResult.FAILURE)

    with pytest.raises(RuntimeError):
        StorageOwnershipRunner(exporter).publish(SHARES, {}, published_at=0.0)

    assert exporter.shut_down
