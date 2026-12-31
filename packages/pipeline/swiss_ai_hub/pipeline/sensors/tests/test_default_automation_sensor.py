"""Automation requests runs, so a code location restart cannot cancel the whole queue through a failed backfill."""

from dagster import asset

from swiss_ai_hub.pipeline.sensors.factory import default_automation_sensor


@asset
def _document() -> None:
    return None


def test_automation_requests_runs_rather_than_backfills() -> None:
    sensor = default_automation_sensor([_document])

    assert sensor.emit_backfills is False
