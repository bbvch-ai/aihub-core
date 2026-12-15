from collections.abc import Sequence

from dagster import AssetsDefinition, AutomationConditionSensorDefinition, DefaultSensorStatus


def default_automation_sensor(
    assets: Sequence[AssetsDefinition], minimum_interval_seconds: int = 60
) -> AutomationConditionSensorDefinition:
    """Requests runs, not backfills: a backfill fails when its code location restarts, and Dagster then cancels every
    run it still had queued, leaving documents parsed but never embedded."""
    return AutomationConditionSensorDefinition(
        "AutomaterializeSensor",
        target=assets,
        default_status=DefaultSensorStatus.RUNNING,
        minimum_interval_seconds=minimum_interval_seconds,
        emit_backfills=False,
    )
