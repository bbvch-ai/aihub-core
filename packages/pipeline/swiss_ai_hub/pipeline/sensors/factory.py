from collections.abc import Sequence

from dagster import AssetsDefinition, AutomationConditionSensorDefinition, DefaultSensorStatus


def default_automation_sensor(
    assets: Sequence[AssetsDefinition], minimum_interval_seconds=60
) -> AutomationConditionSensorDefinition:
    """Sensor required to enable auto asset materialization.

    It requests runs, not backfills. A backfill reloads its assets from the code location on every daemon pass, so a
    code location that restarts while one is in flight fails it, and Dagster cancels every run it still had queued. A
    run requested directly waits in the queue and reaches the code location only when it is launched; at most the runs
    launched during the restart fail, which the ingestion pipeline's failed-ingestion retry sensor then retries.
    """
    return AutomationConditionSensorDefinition(
        "AutomaterializeSensor",
        target=assets,
        default_status=DefaultSensorStatus.RUNNING,
        minimum_interval_seconds=minimum_interval_seconds,
        emit_backfills=False,
    )
